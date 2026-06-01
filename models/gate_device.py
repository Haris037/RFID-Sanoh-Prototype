# -*- coding: utf-8 -*-
"""
Gate Device Model - RFID Hardware Integration
Alur lengkap dengan double-validation (inbound & outbound):
  Gate Masuk : inbound  -> waiting     (scan gate)
  Operator   : waiting  -> internal    (klik Validate Internal)
  Gate Keluar: internal -> waiting_out (scan gate)
  Operator   : waiting_out -> outbound (klik Validate Outbound + buat production.record)

- write_tag: mendukung sequential ASCII (max 12 char) atau Native Hex
- BUG FIX: env.invalidate_all() + re-fetch dev dipindah ke awal loop sebelum
  cek is_active, sehingga deactivate dari UI langsung menghentikan thread
  tanpa perlu restart gate device.
"""
import threading
import datetime
import time
import logging
from odoo import models, fields, api, exceptions
from .rfid_helpers import TcpTransport, Reader, hex_readable

_logger = logging.getLogger(__name__)


class GateDevice(models.Model):
    _name = 'rfid.device'
    _description = 'RFID Gate Device'
    _rec_name = 'name'

    name = fields.Char(string='Device Name', required=True)
    ip_address = fields.Char(string='IP Address', required=True)
    port = fields.Integer(string='Port', required=True, default=4001)
    is_active = fields.Boolean(string='Active / Scanning', default=False, readonly=True)

    # Registry thread daemon per device (class-level)
    _scan_threads = {}

    # ------------------------------------------------------------------
    # Hardware Helpers
    # ------------------------------------------------------------------

    def _open_reader(self) -> Reader:
        """Buka koneksi TCP ke RFID Gate hardware."""
        self.ensure_one()
        return Reader(TcpTransport(self.ip_address, self.port))

    def _notif(self, title, msg, typ='success'):
        return {
            'type': 'ir.actions.client',
            'tag': 'display_notification',
            'params': {'title': title, 'message': msg, 'type': typ, 'sticky': False},
        }

    # ------------------------------------------------------------------
    # Activate / Deactivate
    # ------------------------------------------------------------------

    def action_test_connection(self):
        self.ensure_one()
        try:
            reader = self._open_reader()
            reader.close()
            return self._notif('Test Connection', f'Koneksi ke {self.ip_address}:{self.port} berhasil!', 'success')
        except Exception as e:
            return self._notif('Koneksi Gagal', str(e), 'danger')

    def action_activate(self):
        self.ensure_one()
        if self.is_active:
            return self._notif('Info', 'Scanner sudah aktif.', 'warning')
        self.write({'is_active': True})
        self.env.cr.commit()
        t = threading.Thread(target=self._scan_loop, args=(self.id,), daemon=True)
        t.start()
        GateDevice._scan_threads[self.id] = t
        return self._notif('Activated', 'Auto-scanning gate dimulai.', 'success')

    def action_deactivate(self):
        self.ensure_one()
        self.write({'is_active': False})
        self.env.cr.commit()
        th = GateDevice._scan_threads.pop(self.id, None)
        if th and th.is_alive():
            th.join(timeout=2.0)
        return self._notif('Deactivated', 'Scanning gate dihentikan.', 'warning')

    # ------------------------------------------------------------------
    # Background Scan Loop (Refactored)
    # ------------------------------------------------------------------

    def _scan_loop(self, device_id):
        """
        Background daemon thread:
        - inbound  → waiting     (menunggu verifikasi operator masuk)
        - internal → waiting_out (menunggu verifikasi operator keluar)

        Operator wajib klik Validate di kedua tahap sebelum tag berpindah
        ke internal / outbound. Production record dibuat saat operator
        klik Validate Outbound (bukan di sini).

        Cooldown 20 detik per (tag_hex, location) untuk mencegah duplikasi scan
        selama tag masih dalam jangkauan antena gate.
        """
        from odoo import api as odoo_api

        # Format: {(tag_hex, location): datetime_last_processed}
        processed_tags: dict = {}
        SCAN_COOLDOWN = 20  # detik

        with self.env.registry.cursor() as cr:
            env = odoo_api.Environment(cr, self.env.uid, dict(self.env.context or {}))
            reader = None
            try:
                reader = env['rfid.device'].browse(device_id)._open_reader()

                while True:
                    cr.commit()
                    env.invalidate_all()
                    dev = env['rfid.device'].browse(device_id)
                    if not dev.exists() or not dev.is_active:
                        break

                    try:
                        raw_tags = list(reader.inventory_answer_mode())
                        now = datetime.datetime.now()

                        for raw in raw_tags:
                            tag_hex = hex_readable(raw)

                            # --- Cari tag di database ---
                            tag_rec = env['rfid.tag'].search(
                                [('tag_id', '=', tag_hex)], limit=1
                            )
                            if not tag_rec:
                                try:
                                    ascii_candidate = (
                                        bytes.fromhex(tag_hex)
                                        .replace(b'\x00', b'')
                                        .decode('ascii', errors='ignore')
                                        .strip()
                                    )
                                    if ascii_candidate:
                                        tag_rec = env['rfid.tag'].search(
                                            [('tag_id', '=', ascii_candidate)], limit=1
                                        )
                                except Exception:
                                    pass

                            if not tag_rec or tag_rec.status != 'inuse':
                                continue

                            loc_before = tag_rec.location

                            # Hanya proses tag di dua titik scan gate
                            if loc_before not in ('inbound', 'internal'):
                                continue

                            cooldown_key = (tag_hex, loc_before)
                            last_time = processed_tags.get(cooldown_key)
                            if last_time and (now - last_time).total_seconds() < SCAN_COOLDOWN:
                                continue

                            loc_after = False

                            if loc_before == 'inbound':
                                tag_rec.write({'location': 'waiting'})
                                loc_after = 'waiting'

                            elif loc_before == 'internal':
                                tag_rec.write({'location': 'waiting_out'})
                                loc_after = 'waiting_out'

                            if loc_after:
                                env['gate.log'].create({
                                    'tag_id': tag_rec.id,
                                    'gate_id': device_id,
                                    'location_before': loc_before,
                                    'location_after': loc_after,
                                    'scan_time': now,
                                })
                                cr.commit()
                                processed_tags[cooldown_key] = now
                                _logger.info(
                                    "RFID Gate [device=%s]: tag %s %s → %s",
                                    device_id, tag_hex, loc_before, loc_after,
                                )

                        # Bersihkan cooldown entry yang sudah > 1 jam
                        if processed_tags:
                            processed_tags = {
                                k: v for k, v in processed_tags.items()
                                if (now - v).total_seconds() < 3600
                            }

                    except Exception as e:
                        _logger.exception(
                            "RFID Gate [device=%s] scan error: %s", device_id, e
                        )
                        cr.rollback()

                    time.sleep(0.5)
            finally:
                if reader:
                    try:
                        reader.close()
                    except Exception:
                        pass

    # ------------------------------------------------------------------
    # Write Tag (Refactored - ASCII Sequential / Native Hex)
    # ------------------------------------------------------------------

    def write_tag(self, old_tag_hex: str, text_to_write: str, write_mode: str = 'ascii') -> str:
        """
        Tulis data ke tag RFID.

        Args:
            old_tag_hex (str): EPC hex string tag yang akan ditimpa (untuk addressing).
            text_to_write (str): Nilai yang akan ditulis.
                - Mode 'ascii': string ASCII, maks 12 karakter, akan di-pad ke 12 byte.
                - Mode 'hex'  : string hex murni (jumlah karakter harus genap), ditulis langsung.
            write_mode (str): 'ascii' atau 'hex'.

        Returns:
            str: Hex string yang benar-benar ditulis ke hardware (untuk update tag_id di DB).
        """
        self.ensure_one()

        # --- Validasi & Encoding ---
        if write_mode == 'ascii':
            # Batasi ke 12 karakter ASCII
            clean = text_to_write.strip()[:12]
            if not clean.isascii():
                raise exceptions.UserError("Karakter non-ASCII tidak diperbolehkan pada mode ASCII.")
            # Encode ke bytes, pad dengan null hingga 12 byte (agar genap untuk RFID word)
            encoded_bytes = clean.encode('ascii').ljust(12, b'\x00')
            data_hex_str = encoded_bytes.hex().upper()

        elif write_mode == 'hex':
            clean = text_to_write.strip().replace(' ', '')
            if len(clean) % 2 != 0:
                raise exceptions.UserError("Native Hex harus memiliki jumlah karakter genap.")
            try:
                bytes.fromhex(clean)  # validasi hex valid
            except ValueError:
                raise exceptions.UserError("String Hex tidak valid.")
            encoded_bytes = bytes.fromhex(clean)
            data_hex_str = clean.upper()

        else:
            raise exceptions.UserError(f"write_mode tidak dikenal: '{write_mode}'. Gunakan 'ascii' atau 'hex'.")

        # --- Kirim ke Hardware ---
        reader = self._open_reader()
        try:
            epc_bytes = bytes.fromhex(old_tag_hex)
            res = reader.write_memory(
                epc=epc_bytes,
                memory_bank=1,        # EPC bank
                start_address=2,      # EPC data mulai offset 2
                data_to_write=encoded_bytes,
            )
            if res.status != 0x00:
                raise exceptions.UserError(
                    f"Hardware gagal menulis. Status code: 0x{res.status:02X}"
                )
        finally:
            reader.close()

        return data_hex_str  # nilai yang ditulis (dalam hex), digunakan untuk update tag_id di DB

    # ------------------------------------------------------------------
    # Register Scanned Tags
    # ------------------------------------------------------------------

    def action_register_scanned_tags(self):
        """
        Baca tag fisik di dekat scanner, daftarkan ke rfid.tag & master.tag jika belum ada.
        """
        self.ensure_one()
        RFIDTag = self.env['rfid.tag']
        MasterTag = self.env['master.tag']
        reader = None
        try:
            reader = self._open_reader()
            try:
                wm = reader.work_mode()
                if hasattr(wm, 'inventory_work_mode'):
                    wm.inventory_work_mode = 0x01
                if hasattr(wm, 'work_mode_state'):
                    wm.work_mode_state.beep = True
                reader.set_work_mode(wm)
            except Exception:
                pass

            raw_tags = list(reader.inventory_answer_mode())
            reader.close()
            reader = None

            if not raw_tags:
                return self._notif('Register Tag', 'Tidak ada tag RFID terdeteksi.', 'warning')

            created = 0
            existed = 0
            for raw in raw_tags:
                tag_hex = hex_readable(raw)
                tag_rec = RFIDTag.search([('tag_id', '=', tag_hex)], limit=1)
                if not tag_rec:
                    tag_rec = RFIDTag.create({'tag_id': tag_hex, 'status': 'kosong'})
                    created += 1
                else:
                    existed += 1

                mt_rec = MasterTag.search([('tag_id', '=', tag_rec.id)], limit=1)
                if not mt_rec:
                    MasterTag.create({'tag_id': tag_rec.id})

            msg = f"{created} tag baru didaftarkan."
            if existed:
                msg += f" ({existed} tag sudah terdaftar sebelumnya)."
            return self._notif('Register Tag Sukses', msg, 'success')

        except Exception as e:
            if 'Connection' in str(e) or 'timeout' in str(e).lower():
                raise exceptions.UserError(
                    f"Gagal terhubung ke scanner {self.ip_address}:{self.port}. Pastikan alat menyala."
                )
            return self._notif('Register Gagal', str(e), 'danger')
        finally:
            if reader:
                try:
                    reader.close()
                except Exception:
                    pass