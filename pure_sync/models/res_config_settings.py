import secrets

import requests

from odoo import _, api, fields, models
from odoo.exceptions import UserError, ValidationError


class ResConfigSettings(models.TransientModel):
    _inherit = "res.config.settings"

    pure_sync_mode = fields.Selection(
        [
            ("source", "Source only"),
            ("target", "Target only"),
            ("both", "Source and target"),
        ],
        string="Server Role",
        default="both",
        config_parameter="pure_sync.mode",
        required=True,
    )
    pure_sync_target_url = fields.Char(
        string="Target URL",
        config_parameter="pure_sync.target_url",
    )
    pure_sync_target_db = fields.Char(
        string="Target Database",
        config_parameter="pure_sync.target_db",
    )
    pure_sync_target_login = fields.Char(
        string="Target Login",
        config_parameter="pure_sync.target_login",
    )
    pure_sync_target_password = fields.Char(
        string="Target Password / API Key",
        config_parameter="pure_sync.target_password",
    )
    pure_sync_outbound_token = fields.Char(
        string="Outbound Security Token",
        config_parameter="pure_sync.outbound_token",
    )
    pure_sync_inbound_token = fields.Char(
        string="Inbound Security Token",
        config_parameter="pure_sync.inbound_token",
    )
    pure_sync_endpoint = fields.Char(
        string="Synchronization Endpoint",
        default="/pure_sync/api/v1/sales",
        config_parameter="pure_sync.endpoint",
    )
    pure_sync_timeout = fields.Integer(
        string="Connection Timeout (seconds)",
        default=90,
        config_parameter="pure_sync.timeout",
    )
    pure_sync_verify_ssl = fields.Boolean(
        string="Verify SSL Certificate",
        default=True,
        config_parameter="pure_sync.verify_ssl",
    )
    pure_sync_allow_http = fields.Boolean(
        string="Allow Insecure HTTP",
        default=False,
        config_parameter="pure_sync.allow_http",
    )
    pure_sync_batch_size = fields.Integer(
        string="Batch Size",
        default=20,
        config_parameter="pure_sync.batch_size",
    )
    pure_sync_date_from = fields.Datetime(
        string="Batch Start Date",
    )
    pure_sync_date_to = fields.Datetime(
        string="Batch End Date",
    )
    pure_sync_fallback_journal = fields.Char(
        string="Fallback Payment Journal",
        default="Mashreq",
        config_parameter="pure_sync.fallback_journal",
    )
    pure_sync_delivered_stages = fields.Char(
        string="Delivered Stage Names",
        default="delivered,done,تم التسليم,تم التوصيل",
        config_parameter="pure_sync.delivered_stages",
    )
    pure_sync_post_invoices = fields.Boolean(
        string="Post Delivered Invoices",
        default=True,
        config_parameter="pure_sync.post_invoices",
    )
    pure_sync_register_payments = fields.Boolean(
        string="Register Source Payments",
        default=True,
        config_parameter="pure_sync.register_payments",
    )
    pure_sync_uae_tax_only = fields.Boolean(
        string="Apply Source Taxes Only for UAE",
        default=True,
        config_parameter="pure_sync.uae_tax_only",
    )

    @api.model
    def get_values(self):
        values = super().get_values()
        params = self.env["ir.config_parameter"].sudo()

        date_from = params.get_param("pure_sync.date_from")
        date_to = params.get_param("pure_sync.date_to")

        values.update(
            pure_sync_date_from=(
                fields.Datetime.to_datetime(date_from)
                if date_from
                else False
            ),
            pure_sync_date_to=(
                fields.Datetime.to_datetime(date_to)
                if date_to
                else False
            ),
        )
        return values

    def set_values(self):
        super().set_values()
        params = self.env["ir.config_parameter"].sudo()
        params.set_param(
            "pure_sync.date_from",
            (
                fields.Date.to_string(
                    self.pure_sync_date_from.date()
                )
                if self.pure_sync_date_from
                else False
            ),
        )
        params.set_param(
            "pure_sync.date_to",
            (
                fields.Date.to_string(
                    self.pure_sync_date_to.date()
                )
                if self.pure_sync_date_to
                else False
            ),
        )

    @api.constrains("pure_sync_batch_size")
    def _check_batch_size(self):
        for record in self:
            if not 1 <= record.pure_sync_batch_size <= 500:
                raise ValidationError(
                    _("Batch size must be between 1 and 500.")
                )

    @api.constrains("pure_sync_timeout")
    def _check_timeout(self):
        for record in self:
            if not 5 <= record.pure_sync_timeout <= 600:
                raise ValidationError(
                    _("Connection timeout must be between 5 and 600 seconds.")
                )

    @api.constrains("pure_sync_date_from", "pure_sync_date_to")
    def _check_batch_dates(self):
        for record in self:
            if (
                record.pure_sync_date_from
                and record.pure_sync_date_to
                and record.pure_sync_date_from > record.pure_sync_date_to
            ):
                raise ValidationError(
                    _("Batch end date must be on or after the start date.")
                )

    def action_generate_token(self):
        self.ensure_one()
        token = secrets.token_urlsafe(32)
        self.pure_sync_inbound_token = token
        self.pure_sync_outbound_token = token
        return {
            "type": "ir.actions.client",
            "tag": "display_notification",
            "params": {
                "title": _("PureSync"),
                "message": _(
                    "A new token was generated. Save the settings and "
                    "copy the same token to the connected server."
                ),
                "type": "success",
                "sticky": True,
            },
        }

    def action_test_pure_sync_connection(self):
        self.ensure_one()
        self.set_values()
        SaleOrder = self.env["sale.order"]
        config = SaleOrder._pure_sync_get_config()

        started = fields.Datetime.now()
        try:
            session = SaleOrder._pure_sync_login(config)
            response = session.post(
                config["base_url"] + "/pure_sync/api/v1/ping",
                json={
                    "jsonrpc": "2.0",
                    "params": {
                        "source_database": self.env.cr.dbname,
                    },
                },
                headers={
                    "Content-Type": "application/json",
                    "X-PureSync-Token": config["token"],
                },
                timeout=config["timeout"],
                verify=config["verify_ssl"],
            )
            result_json = response.json()
            result = result_json.get("result", result_json)
            if (
                response.status_code != 200
                or result_json.get("error")
                or not result.get("success")
            ):
                raise UserError(
                    _("Connection test failed:\n%s") % response.text
                )
        except requests.RequestException as error:
            raise UserError(
                _("Connection test failed: %s") % error
            ) from error

        duration = int(
            (fields.Datetime.now() - started).total_seconds() * 1000
        )
        self.env["pure.sync.log"].create_entry(
            reference="Connection Test",
            direction="outgoing",
            status="success",
            operation="test",
            message=result.get("message"),
            response_payload=result_json,
            duration_ms=duration,
        )
        return {
            "type": "ir.actions.client",
            "tag": "display_notification",
            "params": {
                "title": _("PureSync Connection"),
                "message": result.get(
                    "message",
                    _("Connection completed successfully."),
                ),
                "type": "success",
                "sticky": False,
            },
        }
