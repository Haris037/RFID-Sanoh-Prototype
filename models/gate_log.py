# -*- coding: utf-8 -*-
from odoo import models, fields


class GateLog(models.Model):
    _name = 'gate.log'
    _description = 'Gate Scan Log'
    _order = 'scan_time desc'

    tag_id = fields.Many2one('rfid.tag', string='Tag', ondelete='set null')
    gate_id = fields.Many2one('rfid.device', string='Gate Device', ondelete='set null')
    location_before = fields.Selection(
        [
            ('inbound', 'Inbound'),
            ('waiting', 'Waiting Verification'),
            ('internal', 'Internal'),
            ('waiting_out', 'Waiting Outbound Verification'),
            ('outbound', 'Outbound'),
        ],
        string='Location Before',
    )
    location_after = fields.Selection(
        [
            ('inbound', 'Inbound'),
            ('waiting', 'Waiting Verification'),
            ('internal', 'Internal'),
            ('waiting_out', 'Waiting Outbound Verification'),
            ('outbound', 'Outbound'),
        ],
        string='Location After',
    )
    scan_time = fields.Datetime(string='Scan Time', required=True)

    # Computed summary untuk tampilan ringkas di list
    tag_erp_summary = fields.Char(
        string='ERP Parts',
        related='tag_id.erp_summary',
        store=False,
    )
