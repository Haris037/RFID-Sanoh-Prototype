# -*- coding: utf-8 -*-
from odoo import models, fields


class ProductionRecord(models.Model):
    _name = 'production.record'
    _description = 'Production Record'
    _order = 'timestamp desc'

    name = fields.Char(string='Name', required=True)
    customer_partnumber = fields.Char(string='Customer Part Number')
    sanoh_pn = fields.Char(string='Sanoh P/N (ERP Part No)')
    lot_no = fields.Char(string='Lot No')
    qty_total = fields.Integer(string='Qty Total')
    po_number = fields.Char(string='PO Number')
    timestamp = fields.Datetime(string='Timestamp', required=True)
    rfid_tag_id = fields.Many2one('rfid.tag', string='RFID Tag', ondelete='set null')

    def action_reuse_tag(self):
        """Set tag ke Reuse - reset seluruh data tag."""
        self.ensure_one()
        if self.rfid_tag_id:
            self.rfid_tag_id.action_reuse_tag()
        return {
            'type': 'ir.actions.client',
            'tag': 'display_notification',
            'params': {
                'title': 'Reuse Tag',
                'message': 'Tag berhasil direset dan siap digunakan kembali.',
                'type': 'success',
            },
        }
