# -*- coding: utf-8 -*-
{
    'name': 'RFID Raw Material Tracking',
    'version': '18.0.2.0.0',
    'category': 'Inventory',
    'summary': 'Track Raw Material using RFID Gate - PT Sanoh Indonesia',
    'author': 'PT Sanoh Indonesia',
    'depends': ['base', 'mail', 'stock'],
    'data': [
        'security/ir.model.access.csv',
        'views/raw_material_views.xml',
        'views/rfid_tag_views.xml',
        'views/gate_device_views.xml',
        'views/production_views.xml',
        'views/master_tag_views.xml',
        'views/menu.xml',
    ],
    'installable': True,
    'application': True,
    'license': 'LGPL-3',
}
