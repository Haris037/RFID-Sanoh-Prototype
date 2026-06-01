# -*- coding: utf-8 -*-
from odoo import models, fields, api


class MasterTag(models.Model):
    _name = 'master.tag'
    _description = 'Master Tag - Aggregated Dashboard'
    _rec_name = 'tag_id'

    tag_id = fields.Many2one(
        'rfid.tag', string='Tag', required=True, ondelete='cascade', index=True
    )

    # Mirrored / computed fields dari rfid.tag
    location = fields.Selection(
        [
            ('inbound', 'Inbound'),
            ('waiting', 'Waiting Verification'),
            ('internal', 'Internal'),
            ('waiting_out', 'Waiting Outbound Verification'),
            ('outbound', 'Outbound'),
        ],
        string='Location',
        compute='_compute_sync_data',
        store=True,
    )
    status = fields.Selection(
        [('kosong', 'Kosong'), ('reuse', 'Reuse'), ('inuse', 'In Use')],
        string='Status',
        compute='_compute_sync_data',
        store=True,
    )
    # Ringkasan ERP Part No dari semua lines
    erp_summary = fields.Char(
        string='ERP Parts',
        compute='_compute_sync_data',
        store=True,
    )
    line_count = fields.Integer(
        string='# Lines',
        compute='_compute_sync_data',
        store=True,
    )
    timestamp_inbound = fields.Datetime(
        string='Timestamp Inbound',
        compute='_compute_sync_data',
        store=True,
    )
    timestamp_outbound = fields.Datetime(
        string='Timestamp Outbound',
        compute='_compute_sync_data',
        store=True,
    )

    @api.depends(
        'tag_id',
        'tag_id.status',
        'tag_id.location',
        'tag_id.timestamp_inbound',
        'tag_id.timestamp_outbound',
        'tag_id.line_ids',
        'tag_id.line_ids.raw_material_id',
        'tag_id.erp_summary',
    )
    def _compute_sync_data(self):
        for rec in self:
            tag = rec.tag_id
            rec.status = tag.status
            rec.location = tag.location
            rec.erp_summary = tag.erp_summary
            rec.line_count = len(tag.line_ids)
            rec.timestamp_inbound = tag.timestamp_inbound
            rec.timestamp_outbound = tag.timestamp_outbound