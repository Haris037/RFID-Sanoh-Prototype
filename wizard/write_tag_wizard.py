# -*- coding: utf-8 -*-
from odoo import models, fields, exceptions, api
from odoo.addons.rfid_raw_material_tracking.models.rfid_helpers import hex_readable


class WriteTagWizard(models.TransientModel):
    _name = 'write.tag.wizard'
    _description = 'Write Tag Wizard'

    # --- Perangkat & Tag ---
    gate_device_id = fields.Many2one(
        'rfid.device', string='Gate Device', required=True,
    )
    rfid_tag_id = fields.Many2one(
        'rfid.tag', string='Tag RFID',
        domain="[('status', 'in', ['kosong', 'reuse'])]",
    )

    # --- Mode & Nilai Penulisan ---
    write_mode = fields.Selection(
        [
            ('ascii', 'ASCII Sequential (maks 12 karakter)'),
            ('hex', 'Native Hex (langsung ke hardware)'),
        ],
        string='Write Mode',
        default='ascii',
        required=True,
        help=(
            'ASCII Sequential: Tulis identifier urutan bersih, misal "RI1K-00001" (maks 12 char). '
            'Lebih mudah dibaca manusia.\n'
            'Native Hex: Tulis nilai hex langsung ke EPC memory tanpa konversi. '
            'Lebih efisien dan memanfaatkan kapasitas tag penuh.'
        ),
    )
    ascii_value = fields.Char(
        string='ASCII Value (maks 12 karakter)',
        help='Contoh: RI1K-00001. Maksimal 12 karakter ASCII.',
    )
    hex_value = fields.Char(
        string='Hex Value',
        help='Hex string murni, jumlah karakter harus genap. Contoh: 5249314B00000001',
    )

    # --- Computed: preview nilai yang akan ditulis ---
    preview_value = fields.Char(
        string='Preview (yang akan ditulis)',
        compute='_compute_preview',
        store=False,
    )

    @api.depends('write_mode', 'ascii_value', 'hex_value')
    def _compute_preview(self):
        for rec in self:
            if rec.write_mode == 'ascii' and rec.ascii_value:
                clean = rec.ascii_value.strip()[:12]
                hex_preview = clean.encode('ascii', errors='ignore').ljust(12, b'\x00').hex().upper()
                rec.preview_value = f'"{clean}" → HEX: {hex_preview}'
            elif rec.write_mode == 'hex' and rec.hex_value:
                rec.preview_value = rec.hex_value.strip().upper()
            else:
                rec.preview_value = '-'

    def action_scan_once(self):
        """Scan tag fisik sekali, isi rfid_tag_id dengan tag yang terdeteksi."""
        self.ensure_one()
        if not self.gate_device_id:
            raise exceptions.UserError("Pilih Gate Device terlebih dahulu.")

        reader = None
        try:
            reader = self.gate_device_id._open_reader()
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
                raise exceptions.UserError(
                    "Tidak ada tag RFID terdeteksi. Dekatkan tag ke antena dan coba lagi."
                )

            scanned_hex_list = [hex_readable(raw) for raw in raw_tags]
            tag_rec = self.env['rfid.tag'].search([
                ('tag_id', 'in', scanned_hex_list),
                ('status', 'in', ['kosong', 'reuse']),
            ], limit=1)

            if not tag_rec:
                raise exceptions.UserError(
                    f"Tag terdeteksi ({', '.join(scanned_hex_list)}) namun belum terdaftar "
                    f"di database atau statusnya bukan 'Kosong'/'Reuse'."
                )

            self.rfid_tag_id = tag_rec.id

            return {
                'type': 'ir.actions.act_window',
                'res_model': 'write.tag.wizard',
                'res_id': self.id,
                'view_mode': 'form',
                'target': 'new',
            }

        except exceptions.UserError:
            raise
        except Exception as e:
            if 'Connection' in str(e) or 'timeout' in str(e).lower():
                raise exceptions.UserError(
                    f"Gagal terhubung ke scanner "
                    f"{self.gate_device_id.ip_address}:{self.gate_device_id.port}."
                )
            raise exceptions.UserError(f"Scan gagal: {e}")
        finally:
            if reader:
                try:
                    reader.close()
                except Exception:
                    pass

    def action_write_tag(self):
        """
        Tulis identifier ke tag RFID fisik, lalu update tag_id di database Odoo.
        Setelah write berhasil, tag siap di-assign material lines oleh operator.
        """
        self.ensure_one()
        tag = self.rfid_tag_id
        dev = self.gate_device_id

        if not tag:
            raise exceptions.UserError("Pilih atau scan Tag RFID terlebih dahulu.")

        # --- Validasi input sesuai mode ---
        if self.write_mode == 'ascii':
            if not self.ascii_value or not self.ascii_value.strip():
                raise exceptions.UserError("Masukkan ASCII Value yang akan ditulis ke tag.")
            text_to_write = self.ascii_value.strip()[:12]
        else:
            if not self.hex_value or not self.hex_value.strip():
                raise exceptions.UserError("Masukkan Hex Value yang akan ditulis ke tag.")
            text_to_write = self.hex_value.strip()

        try:
            # Panggil write_tag di gate_device dengan mode yang dipilih
            written_hex = dev.write_tag(
                old_tag_hex=tag.tag_id,
                text_to_write=text_to_write,
                write_mode=self.write_mode,
            )

            new_tag_id = written_hex  # selalu HEX, konsisten dengan output hardware

            write_vals = {
                'tag_id': new_tag_id,
                'status': 'inuse',
                'location': 'inbound',
            }
            # Simpan label ASCII yang manusia-baca di field terpisah
            if self.write_mode == 'ascii' and self.ascii_value:
                write_vals['ascii_label'] = self.ascii_value.strip()[:12]
            tag.write(write_vals)

            # Update atau buat master.tag entry
            master = self.env['master.tag'].search([('tag_id', '=', tag.id)], limit=1)
            if not master:
                self.env['master.tag'].create({'tag_id': tag.id})
            else:
                master._compute_sync_data()

        except exceptions.UserError:
            raise
        except Exception as e:
            raise exceptions.UserError(f"Gagal menulis ke tag RFID: {e}")

        return {
            'type': 'ir.actions.client',
            'tag': 'display_notification',
            'params': {
                'title': 'Write Tag Berhasil',
                'message': (
                    f'Tag ID (HEX): {new_tag_id}. '
                    + (f'Label ASCII: "{self.ascii_value.strip()[:12]}". ' if self.write_mode == 'ascii' else '')
                    + 'Silakan tambahkan Material Lines pada tag ini.'
                ),
                'type': 'success',
                'sticky': True,
            },
        }
