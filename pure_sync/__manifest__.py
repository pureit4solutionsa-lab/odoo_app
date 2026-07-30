{
    "name": "PureSync - Odoo Sales Migration",
    "version": "19.0.1.0.5",
    "category": "Sales/Sales",
    "summary": "Securely synchronize sales, deliveries, invoices and payments between Odoo databases",
    "description": """
PureSync synchronizes the complete sales workflow between Odoo databases:
customers, products, sales orders, delivery status, tracking references,
invoices, original business dates and registered customer payments.
""",
    "author": "Pure IT Solutions",
    "website": "",
    "support": "pureit4solutionsa@gmail.com",
    "license": "OPL-1",
    "price": 650.0,
    "currency": "USD",
    "depends": [
        "sale_management",
        "sale_stock",
        "delivery",
        "account",
    ],
    "external_dependencies": {
        "python": ["requests"],
    },
    "data": [
        "security/pure_sync_security.xml",
        "security/ir.model.access.csv",
        "views/res_config_settings_views.xml",
        "views/pure_sync_log_views.xml",
        "views/sale_order_views.xml",
        "views/pure_sync_menus.xml",
    ],
    "images": [
        "static/description/banner.png",
    ],
    "installable": True,
    "application": True,
    "auto_install": False,
}
