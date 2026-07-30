import logging
from datetime import datetime, time

import requests

from odoo import _, api, fields, models
from odoo.exceptions import UserError, ValidationError

_logger = logging.getLogger(__name__)


class SaleOrder(models.Model):
    _inherit = "sale.order"

    pure_sync_sent = fields.Boolean(
        string="PureSync Sent",
        copy=False,
        readonly=True,
        index=True,
    )
    pure_sync_sent_date = fields.Datetime(
        string="PureSync Sent Date",
        copy=False,
        readonly=True,
    )
    pure_sync_last_status = fields.Selection(
        [
            ("success", "Success"),
            ("failed", "Failed"),
        ],
        string="PureSync Status",
        copy=False,
        readonly=True,
        index=True,
    )
    pure_sync_last_message = fields.Text(
        string="PureSync Last Message",
        copy=False,
        readonly=True,
    )
    pure_sync_source_database = fields.Char(
        string="Source Database",
        copy=False,
        readonly=True,
        index=True,
    )
    pure_sync_source_order_id = fields.Integer(
        string="Source Order ID",
        copy=False,
        readonly=True,
        index=True,
    )
    pure_sync_log_ids = fields.One2many(
        "pure.sync.log",
        "sale_order_id",
        string="PureSync Logs",
        readonly=True,
    )
    pure_sync_log_count = fields.Integer(
        compute="_compute_pure_sync_log_count",
    )

    _pure_sync_source_order_unique = models.Constraint(
        "unique(company_id, pure_sync_source_database, "
        "pure_sync_source_order_id)",
        "This source order has already been synchronized.",
    )

    def _compute_pure_sync_log_count(self):
        for order in self:
            order.pure_sync_log_count = self.env[
                "pure.sync.log"
            ].search_count([
                ("sale_order_id", "=", order.id),
            ])

    @api.model
    def _pure_sync_param_bool(self, key, default=False):
        value = self.env["ir.config_parameter"].sudo().get_param(
            key,
            str(default),
        )
        return str(value).strip().lower() in (
            "1",
            "true",
            "yes",
            "on",
        )

    @api.model
    def _pure_sync_get_config(self):
        params = self.env["ir.config_parameter"].sudo()
        base_url = params.get_param("pure_sync.target_url", "").rstrip("/")
        config = {
            "mode": params.get_param("pure_sync.mode", "both"),
            "base_url": base_url,
            "db": params.get_param("pure_sync.target_db", ""),
            "login": params.get_param("pure_sync.target_login", ""),
            "password": params.get_param(
                "pure_sync.target_password",
                "",
            ),
            "token": params.get_param(
                "pure_sync.outbound_token",
                "",
            ),
            "endpoint": params.get_param(
                "pure_sync.endpoint",
                "/pure_sync/api/v1/sales",
            ),
            "timeout": int(
                params.get_param("pure_sync.timeout", "90") or 90
            ),
            "verify_ssl": self._pure_sync_param_bool(
                "pure_sync.verify_ssl",
                True,
            ),
            "allow_http": self._pure_sync_param_bool(
                "pure_sync.allow_http",
                False,
            ),
        }
        if config["mode"] not in ("source", "both"):
            raise UserError(
                _("This server is not configured as a PureSync source.")
            )
        missing = [
            label
            for key, label in (
                ("base_url", _("Target URL")),
                ("db", _("Target Database")),
                ("login", _("Target Login")),
                ("password", _("Target Password / API Key")),
                ("token", _("Outbound Security Token")),
            )
            if not config[key]
        ]
        if missing:
            raise UserError(
                _("Complete the PureSync settings: %s")
                % ", ".join(missing)
            )
        if (
            not config["base_url"].lower().startswith("https://")
            and not config["allow_http"]
        ):
            raise UserError(
                _(
                    "PureSync requires HTTPS. Enable 'Allow Insecure HTTP' "
                    "only for an isolated test environment."
                )
            )
        if not config["endpoint"].startswith("/"):
            config["endpoint"] = "/" + config["endpoint"]
        config["timeout"] = max(5, min(config["timeout"], 600))
        return config

    @api.model
    def _pure_sync_login(self, config):
        session = requests.Session()
        login_url = config["base_url"] + "/web/session/authenticate"
        try:
            response = session.post(
                login_url,
                json={
                    "jsonrpc": "2.0",
                    "params": {
                        "db": config["db"],
                        "login": config["login"],
                        "password": config["password"],
                    },
                },
                headers={"Content-Type": "application/json"},
                timeout=config["timeout"],
                verify=config["verify_ssl"],
            )
            response.raise_for_status()
            result = response.json()
        except requests.RequestException as error:
            raise UserError(
                _("Target login connection failed: %s") % error
            ) from error
        except ValueError as error:
            raise UserError(
                _("Target login returned an invalid response.")
            ) from error
        if result.get("error") or not result.get("result"):
            message = (
                result.get("error", {})
                .get("data", {})
                .get("message")
                or result.get("error", {}).get("message")
                or response.text
            )
            raise UserError(_("Target login failed: %s") % message)
        return session

    def _pure_sync_delivery(self):
        self.ensure_one()
        return self.picking_ids.filtered(
            lambda picking: (
                picking.picking_type_id.code == "outgoing"
                and picking.state != "cancel"
            )
        ).sorted(
            key=lambda picking: picking.id,
            reverse=True,
        )[:1]

    def _pure_sync_invoice(self):
        self.ensure_one()
        return self.invoice_ids.filtered(
            lambda invoice: (
                invoice.move_type == "out_invoice"
                and invoice.state != "cancel"
            )
        ).sorted(
            key=lambda invoice: invoice.id,
            reverse=True,
        )[:1]

    def _pure_sync_note_value(self):
        self.ensure_one()
        if "x_studio_note" not in self._fields:
            return ""
        value = self["x_studio_note"]
        if not value:
            return ""
        if hasattr(value, "display_name"):
            return value.display_name or ""
        return str(value).strip()

    def _pure_sync_payment_payload(self):
        self.ensure_one()
        invoice = self._pure_sync_invoice()
        if not invoice:
            return {
                "invoice_state": False,
                "invoice_date": False,
                "invoice_due_date": False,
                "payment_state": False,
                "journal_name": "",
                "journal_code": "",
                "payment_date": False,
            }

        payments = self.env["account.payment"]
        if hasattr(invoice, "_get_reconciled_payments"):
            payments = invoice._get_reconciled_payments()
        payment = (
            payments.sorted(
                key=lambda record: (record.date, record.id),
                reverse=True,
            )[:1]
            if payments
            else payments
        )
        return {
            "invoice_state": invoice.state,
            "invoice_date": (
                fields.Date.to_string(invoice.invoice_date)
                if invoice.invoice_date
                else False
            ),
            "invoice_due_date": (
                fields.Date.to_string(invoice.invoice_date_due)
                if invoice.invoice_date_due
                else False
            ),
            "payment_state": invoice.payment_state,
            "journal_name": (
                payment.journal_id.name
                if payment and payment.journal_id
                else ""
            ),
            "journal_code": (
                payment.journal_id.code
                if payment and payment.journal_id
                else ""
            ),
            "payment_date": (
                fields.Date.to_string(payment.date)
                if payment and payment.date
                else False
            ),
        }

    def _pure_sync_payload(self):
        self.ensure_one()
        partner = self.partner_id
        delivery = self._pure_sync_delivery()
        lines = []
        for line in self.order_line.filtered(
            lambda record: (
                not record.display_type
                and record.product_id
            )
        ):
            if line.product_uom_qty <= 0:
                raise ValidationError(
                    _("Quantity must be positive for %s.")
                    % line.product_id.display_name
                )
            tax_field = (
                "tax_ids"
                if "tax_ids" in line._fields
                else "tax_id"
            )
            lines.append({
                "source_line_id": line.id,
                "product": line.product_id.name or "",
                "product_code": (
                    line.product_id.default_code or ""
                ),
                "description": line.name or "",
                "qty": line.product_uom_qty,
                "price_unit": line.price_unit,
                "discount": line.discount or 0.0,
                "taxes": line[tax_field].mapped("name"),
            })
        if not lines:
            raise ValidationError(
                _("Sale order %s has no product lines.") % self.name
            )
        stage = (
            self["x_studio_delivery_stage"]
            if "x_studio_delivery_stage" in self._fields
            else ""
        )
        if hasattr(stage, "display_name"):
            stage = stage.display_name
        return {
            "source_database": self.env.cr.dbname,
            "source_company_id": self.company_id.id,
            "source_order_id": self.id,
            "reference": self.name or "",
            "sale_state": self.state or "",
            "date_order": (
                fields.Datetime.to_string(self.date_order)
                if self.date_order
                else False
            ),
            "contact_name": partner.name or "",
            "phone": partner.phone or partner.mobile or "",
            "whatsapp": partner.mobile or partner.phone or "",
            "country": partner.country_id.name or "",
            "country_code": partner.country_id.code or "",
            "city": partner.city or "",
            "street": partner.street or "",
            "street2": partner.street2 or "",
            "zip": partner.zip or "",
            "email": partner.email or "",
            "note": self.note or "",
            "currency": self.currency_id.name or "",
            "shipping_company": (
                self.carrier_id.name
                if self.carrier_id
                else ""
            ),
            "tracking_reference": (
                delivery.carrier_tracking_ref
                if delivery
                else ""
            ),
            "delivery_stage": str(stage or "").strip(),
            "invoice_note": self._pure_sync_note_value(),
            "payment_info": self._pure_sync_payment_payload(),
            "lines": lines,
        }

    def _pure_sync_send(self, config=False, session=False):
        self.ensure_one()
        config = config or self._pure_sync_get_config()
        session = session or self._pure_sync_login(config)
        payload = self._pure_sync_payload()
        started = fields.Datetime.now()
        result_json = {}
        response_text = ""
        try:
            response = session.post(
                config["base_url"] + config["endpoint"],
                json={
                    "jsonrpc": "2.0",
                    "params": payload,
                },
                headers={
                    "Content-Type": "application/json",
                    "X-PureSync-Token": config["token"],
                },
                timeout=config["timeout"],
                verify=config["verify_ssl"],
            )
            response_text = response.text or ""
            response.raise_for_status()
            result_json = response.json()
            result = result_json.get("result", result_json)
            if result_json.get("error"):
                raise UserError(
                    _("Target API error: %s") % response_text
                )
            if not isinstance(result, dict) or not result.get("success"):
                message = (
                    result.get("message")
                    if isinstance(result, dict)
                    else response_text
                )
                raise UserError(
                    _("Synchronization failed: %s") % message
                )
        except (
            requests.RequestException,
            ValueError,
            UserError,
        ) as error:
            duration = int(
                (
                    fields.Datetime.now() - started
                ).total_seconds() * 1000
            )
            self.sudo().write({
                "pure_sync_last_status": "failed",
                "pure_sync_last_message": str(error),
            })
            self.env["pure.sync.log"].create_entry(
                reference=self.name,
                direction="outgoing",
                status="failed",
                sale_order=self,
                source_database=self.env.cr.dbname,
                source_order_id=self.id,
                message=str(error),
                request_payload=payload,
                response_payload=result_json or response_text,
                duration_ms=duration,
            )
            raise UserError(
                _("PureSync failed for %s: %s")
                % (self.name, error)
            ) from error

        duration = int(
            (fields.Datetime.now() - started).total_seconds() * 1000
        )
        message = result.get(
            "message",
            _("Synchronized successfully."),
        )
        self.sudo().write({
            "pure_sync_sent": True,
            "pure_sync_sent_date": fields.Datetime.now(),
            "pure_sync_last_status": "success",
            "pure_sync_last_message": message,
        })
        self.env["pure.sync.log"].create_entry(
            reference=self.name,
            direction="outgoing",
            status="success",
            sale_order=self,
            source_database=self.env.cr.dbname,
            source_order_id=self.id,
            message=message,
            request_payload=payload,
            response_payload=result_json,
            duration_ms=duration,
        )
        return result

    def action_send_to_pure_sync(self):
        config = self._pure_sync_get_config()
        session = self._pure_sync_login(config)
        messages = []
        failed_messages = []
        for order in self:
            try:
                result = order._pure_sync_send(
                    config=config,
                    session=session,
                )
                messages.append(
                    "%s — %s"
                    % (
                        order.name,
                        result.get(
                            "message",
                            _("Synchronized"),
                        ),
                    )
                )
            except UserError as error:
                failed_messages.append(
                    "%s — %s" % (order.name, error)
                )
        all_messages = messages + failed_messages
        return {
            "type": "ir.actions.client",
            "tag": "display_notification",
            "params": {
                "title": _("PureSync"),
                "message": "\n".join(all_messages),
                "type": (
                    "danger"
                    if failed_messages
                    else "success"
                ),
                "sticky": bool(failed_messages) or len(messages) > 5,
            },
        }

    def action_view_pure_sync_logs(self):
        self.ensure_one()
        action = self.env.ref(
            "pure_sync.action_pure_sync_log"
        ).read()[0]
        action["domain"] = [
            ("sale_order_id", "=", self.id),
        ]
        action["context"] = {
            "default_sale_order_id": self.id,
            "default_reference": self.name,
        }
        return action

    @api.model
    def cron_send_batch(self):
        params = self.env["ir.config_parameter"].sudo()
        mode = params.get_param("pure_sync.mode", "both")
        if mode not in ("source", "both"):
            return
        date_from = fields.Date.to_date(
            params.get_param("pure_sync.date_from")
        )
        date_to = fields.Date.to_date(
            params.get_param("pure_sync.date_to")
        )
        if not date_from or not date_to:
            _logger.info(
                "PureSync batch skipped: configure the date range."
            )
            return
        batch_size = int(
            params.get_param("pure_sync.batch_size", "20") or 20
        )
        batch_size = max(1, min(batch_size, 500))
        start_dt = datetime.combine(date_from, time.min)
        end_dt = datetime.combine(date_to, time.max)
        orders = self.search(
            [
                ("date_order", ">=", start_dt),
                ("date_order", "<=", end_dt),
                ("state", "in", ("sale", "done")),
                "|",
                ("pure_sync_sent", "=", False),
                ("pure_sync_last_status", "=", "failed"),
            ],
            order="date_order, id",
            limit=batch_size,
        )
        if not orders:
            return
        config = self._pure_sync_get_config()
        session = self._pure_sync_login(config)
        for order in orders:
            order_id = order.id
            try:
                order._pure_sync_send(
                    config=config,
                    session=session,
                )
                self.env.cr.commit()
            except Exception as error:
                self.env.cr.rollback()
                failed_order = self.browse(order_id).exists()
                if failed_order:
                    error_message = (
                        "Scheduled synchronization failed: %s"
                        % error
                    )
                    failed_order.sudo().write({
                        "pure_sync_last_status": "failed",
                        "pure_sync_last_message": error_message,
                    })
                    self.env["pure.sync.log"].create_entry(
                        reference=failed_order.name,
                        direction="outgoing",
                        status="failed",
                        operation="batch",
                        sale_order=failed_order,
                        source_database=self.env.cr.dbname,
                        source_order_id=failed_order.id,
                        message=error_message,
                    )
                    self.env.cr.commit()
                _logger.exception(
                    "PureSync scheduled synchronization failed "
                    "for sale order ID %s",
                    order_id,
                )
