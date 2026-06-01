# -*- coding: utf-8 -*-
from odoo import models, fields, api


class RawMaterial(models.Model):
    _name = 'raw.material'
    _description = 'Raw Material'
    _rec_name = 'erp_part_no'

    erp_part_no = fields.Char(string='ERP Part No', required=True, index=True)
    sup_part_no = fields.Char(string='Sup Part No')
    part_name = fields.Char(string='Part Name')
    supplier = fields.Char(string='Supplier')
    status_moving = fields.Selection(
        [('slow', 'Slow Moving'), ('fast', 'Fast Moving')],
        string='Status Moving',
    )
    description = fields.Text(string='Description')
    snp_qty = fields.Integer(string='SNP Qty')
    status_labeling = fields.Selection(
        [('not', 'NOT'), ('done', 'DONE')],
        string='Status Labeling',
        default='not',
        required=True,
    )

    def action_set_label_done(self):
        self.ensure_one()
        self.write({'status_labeling': 'done'})
