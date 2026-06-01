from odoo import models, fields, api
import datetime

class RFIDTagLine(models.Model):
    _name = 'rfid.tag.line'
    _order = 'id asc'

    tag_id = fields.Many2one(
        'rfid.tag',
        string='Tag',
        required=True,
        ondelete='cascade',
        index=True,
    )

    raw_material_id = fields.Many2one(
        'raw.material',
        string='ERP Part No / Raw Material',
        ondelete='set null',
    )

    lot_no = fields.Char(string='Lot No')
    qty_total = fields.Integer(string='Qty Total', default=0)
    delivery_date = fields.Date(string='Delivery Date')
    po_number = fields.Char(string='PO Number')
    code_qr = fields.Char(string='Code QR')

    # Related fields dari raw.material — untuk ditampilkan di list view Internal Warehouse
    sup_part_no = fields.Char(
        string='SUP. Part No',
        related='raw_material_id.sup_part_no',
        store=False,
        readonly=True,
    )
    part_name = fields.Char(
        string='Part Name',
        related='raw_material_id.part_name',
        store=False,
        readonly=True,
    )
    supplier_name = fields.Char(
        string='Supplier',
        related='raw_material_id.supplier',
        store=False,
        readonly=True,
    )

    # Computed: "SNP Qty / Total Qty" → contoh: "50/600"
    qty_snp_total = fields.Char(
        string='SNP Qty / Total Qty',
        compute='_compute_qty_snp_total',
        store=False,
    )

    @api.depends('raw_material_id.snp_qty', 'qty_total')
    def _compute_qty_snp_total(self):
        for rec in self:
            snp = rec.raw_material_id.snp_qty or 0
            total = rec.qty_total or 0
            rec.qty_snp_total = f"{snp}/{total}"


class RFIDTag(models.Model):
    _name = 'rfid.tag'
    _description = 'RFID Tag'
    _rec_name = 'tag_id'

    tag_id = fields.Char(
        string='Tag ID (HEX)',
        required=True,
        index=True,
    )

    ascii_label = fields.Char(
        string='Label ASCII',
    )

    status = fields.Selection(
        [('kosong', 'Kosong'), ('reuse', 'Reuse'), ('inuse', 'In Use')],
        string='Status',
        default='kosong',
        required=True,
    )

    location = fields.Selection(
        [
            ('inbound', 'Inbound'),
            ('waiting', 'Waiting Verification'),
            ('internal', 'Internal'),
            ('waiting_out', 'Waiting Outbound Verification'),
            ('outbound', 'Outbound'),
        ],
        string='Location',
    )

    # One2many ke rfid.tag.line - satu tag bisa membawa banyak ERP code
    line_ids = fields.One2many(
        'rfid.tag.line',
        'tag_id',
        string='Material Lines',
    )

    timestamp_inbound = fields.Datetime(
        string='Timestamp Inbound',
        readonly=True,
        help='Diisi saat operator klik Validate (bukan saat scan masuk pertama kali).',
    )
    timestamp_outbound = fields.Datetime(
        string='Timestamp Outbound',
        readonly=True,
    )

    # ERP codes dari semua lines
    erp_summary = fields.Char(
        string='ERP Parts (Summary)',
        compute='_compute_erp_summary',
        store=False,
    )

    @api.depends('line_ids', 'line_ids.raw_material_id')
    def _compute_erp_summary(self):
        for rec in self:
            parts = rec.line_ids.mapped('raw_material_id.erp_part_no')
            rec.erp_summary = ', '.join(filter(None, parts)) or '-'

    # Actions

    def action_validate_internal(self):
        """
        Operator klik tombol VALIDATE di view 'Waiting Verification'.
        Transisi: waiting -> internal, catat timestamp_inbound sekarang.
        """
        for rec in self:
            if rec.location != 'waiting':
                continue
            now = datetime.datetime.now()
            rec.write({
                'location': 'internal',
                'timestamp_inbound': now,
            })
        return {
            'type': 'ir.actions.client',
            'tag': 'display_notification',
            'params': {
                'title': 'Validasi Berhasil',
                'message': f'{len(self)} tag berhasil dipindahkan ke Internal Warehouse.',
                'type': 'success',
                'sticky': False,
            },
        }

    def action_reuse_tag(self):
        """Reset tag menjadi Reuse / Kosong - dipanggil dari Production."""
        self.ensure_one()
        self.write({
            'status': 'reuse',
            'location': False,
            'timestamp_inbound': False,
            'timestamp_outbound': False,
        })
        # Hapus semua lines agar tag siap diisi ulang
        self.line_ids.unlink()
        return {
            'type': 'ir.actions.client',
            'tag': 'display_notification',
            'params': {
                'title': 'Tag Reset',
                'message': f'Tag {self.tag_id} siap digunakan kembali (Reuse).',
                'type': 'success',
            },
        }

    def action_validate_outbound(self):
        """
        Operator klik tombol VALIDATE OUTBOUND di view 'Waiting Outbound Verification'
        Transisi: waiting_out -> outbound, catat timestamp + buat production.record
        """
        for rec in self:
            if rec.location != 'waiting_out':
                continue

            now = datetime.datetime.now()
            rec.write({
                'location': 'outbound',
                'timestamp_outbound': now,
            })

            for line in rec.line_ids:
                rm = line.raw_material_id
                erp_pn = rm.erp_part_no if rm else '-'
                sup_pn = rm.sup_part_no if rm else '-'
                self.env['production.record'].create({
                    'name': f"Prod-{erp_pn}-{now.strftime('%Y%m%d%H%M')}",
                    'customer_partnumber': sup_pn,
                    'sanoh_pn': erp_pn,
                    'lot_no': line.lot_no or '',
                    'qty_total': line.qty_total or 0,
                    'po_number': line.po_number or '',
                    'timestamp': now,
                    'rfid_tag_id': rec.id,
                })

        return {
            'type': 'ir.actions.client',
            'tag': 'display_notification',
            'params': {
                'title': 'Validasi Keluar Berhasil',
                'message': f'{len(self)} tag berhasil divalidasi keluar ke produksi.',
                'type': 'success',
            },
        }