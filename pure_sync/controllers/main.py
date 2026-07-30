import hmac
import logging

from odoo import fields, http
from odoo.http import request

_logger = logging.getLogger(__name__)


class PureSyncController(http.Controller):

    def _text(self, value):
        return str(value or "").strip()

    def _param_bool(self, key, default=False):
        value = request.env[
            "ir.config_parameter"
        ].sudo().get_param(key, str(default))
        return str(value).strip().lower() in (
            "1",
            "true",
            "yes",
            "on",
        )

    def _check_access(self):
        params = request.env["ir.config_parameter"].sudo()
        mode = params.get_param("pure_sync.mode", "both")
        if mode not in ("target", "both"):
            raise ValueError(
                "This server is not configured as a PureSync target."
            )
        expected = params.get_param(
            "pure_sync.inbound_token",
            "",
        )
        received = request.httprequest.headers.get(
            "X-PureSync-Token",
            "",
        )
        if (
            not expected
            or not received
            or not hmac.compare_digest(expected, received)
        ):
            raise ValueError("Invalid PureSync security token.")

    def _date(self, value, label):
        if not value:
            return False
        try:
            return fields.Date.to_date(value)
        except (TypeError, ValueError) as error:
            raise ValueError(
                "Invalid %s: %s" % (label, value)
            ) from error

    def _datetime(self, value, label):
        if not value:
            return False
        try:
            return fields.Datetime.to_datetime(value)
        except (TypeError, ValueError) as error:
            raise ValueError(
                "Invalid %s: %s" % (label, value)
            ) from error

    def _float(self, value, label, default=0.0):
        if value in (None, False, ""):
            return default
        try:
            return float(value)
        except (TypeError, ValueError) as error:
            raise ValueError(
                "Invalid %s: %s" % (label, value)
            ) from error

    def _country(self, data):
        Country = request.env["res.country"].sudo()
        code = self._text(data.get("country_code")).upper()
        name = self._text(data.get("country"))
        country = (
            Country.search([("code", "=", code)], limit=1)
            if code
            else Country
        )
        if country:
            return country
        normalized = name.lower()
        if normalized in (
            "ae",
            "uae",
            "united arab emirates",
            "الإمارات",
            "الامارات",
            "الإمارات العربية المتحدة",
        ):
            return Country.search([("code", "=", "AE")], limit=1)
        return (
            Country.search([("name", "=ilike", name)], limit=1)
            if name
            else Country
        )

    def _partner(self, data, country):
        Partner = request.env["res.partner"].sudo()
        phone = self._text(data.get("phone"))
        mobile = self._text(data.get("whatsapp"))
        email = self._text(data.get("email"))
        partner = (
            Partner.search(
                [
                    ("phone", "=", phone),
                    ("company_id", "in", [False, request.env.company.id]),
                ],
                limit=1,
            )
            if phone
            else Partner
        )
        if not partner and mobile:
            partner = Partner.search(
                [
                    ("mobile", "=", mobile),
                    ("company_id", "in", [False, request.env.company.id]),
                ],
                limit=1,
            )
        if not partner and email:
            partner = Partner.search(
                [
                    ("email", "=ilike", email),
                    ("company_id", "in", [False, request.env.company.id]),
                ],
                limit=1,
            )
        values = {
            "name": (
                self._text(data.get("contact_name"))
                or "New Customer"
            ),
            "phone": phone or False,
            "mobile": mobile or False,
            "email": email or False,
            "city": self._text(data.get("city")) or False,
            "street": self._text(data.get("street")) or False,
            "street2": self._text(data.get("street2")) or False,
            "zip": self._text(data.get("zip")) or False,
            "country_id": country.id if country else False,
        }
        if not partner:
            return Partner.create(values)
        updates = {}
        for key, value in values.items():
            if value and partner[key] != value:
                updates[key] = value
        if updates:
            partner.write(updates)
        return partner

    def _carrier(self, name):
        Carrier = request.env["delivery.carrier"].sudo()
        name = self._text(name)
        return (
            Carrier.search(
                [
                    ("name", "=ilike", name),
                    ("company_id", "in", [False, request.env.company.id]),
                ],
                limit=1,
            )
            if name
            else Carrier
        )

    def _pricelist(self, currency_name):
        Pricelist = request.env["product.pricelist"].sudo()
        currency_name = self._text(currency_name).upper()
        if not currency_name:
            return Pricelist
        return Pricelist.search(
            [
                ("currency_id.name", "=", currency_name),
                ("company_id", "in", [False, request.env.company.id]),
                ("active", "=", True),
            ],
            limit=1,
        )

    def _product(self, line):
        Product = request.env["product.product"].sudo()
        code = self._text(line.get("product_code"))
        name = self._text(line.get("product"))
        product = (
            Product.search(
                [
                    ("default_code", "=", code),
                    ("company_id", "in", [False, request.env.company.id]),
                ],
                limit=1,
            )
            if code and "company_id" in Product._fields
            else (
                Product.search(
                    [("default_code", "=", code)],
                    limit=1,
                )
                if code
                else Product
            )
        )
        if not product and name:
            product = Product.search(
                [("name", "=ilike", name)],
                limit=1,
            )
        if product:
            return product
        unit = request.env.ref("uom.product_uom_unit")
        values = {
            "name": name or code or "Unnamed Product",
            "default_code": code or False,
            "type": "consu",
            "sale_ok": True,
            "purchase_ok": False,
            "uom_id": unit.id,
            "uom_po_id": unit.id,
        }
        if "company_id" in Product._fields:
            values["company_id"] = request.env.company.id
        return Product.create(values)

    def _taxes(self, names, country):
        Tax = request.env["account.tax"].sudo()
        uae_only = self._param_bool(
            "pure_sync.uae_tax_only",
            True,
        )
        if uae_only and (
            not country
            or country.code != "AE"
        ):
            return Tax
        names = [
            self._text(name)
            for name in (names or [])
            if self._text(name)
        ]
        taxes = (
            Tax.search([
                ("name", "in", names),
                ("type_tax_use", "=", "sale"),
                ("company_id", "=", request.env.company.id),
                ("active", "=", True),
            ])
            if names
            else Tax
        )
        if (
            not taxes
            and country
            and country.code == "AE"
        ):
            taxes = Tax.search(
                [
                    ("amount", "=", 5.0),
                    ("type_tax_use", "=", "sale"),
                    ("company_id", "=", request.env.company.id),
                    ("active", "=", True),
                ],
                limit=1,
            )
        return taxes

    def _sync_lines(
        self,
        sale,
        payload,
        country,
        source_database,
    ):
        Line = request.env["sale.order.line"].sudo()
        synchronized = []
        for item in payload:
            source_line_id = int(
                item.get("source_line_id") or 0
            )
            if not source_line_id:
                raise ValueError(
                    "Every line requires source_line_id."
                )
            product = self._product(item)
            line = Line.search(
                [
                    (
                        "order_id",
                        "=",
                        sale.id,
                    ),
                    (
                        "pure_sync_source_database",
                        "=",
                        source_database,
                    ),
                    (
                        "pure_sync_source_line_id",
                        "=",
                        source_line_id,
                    ),
                ],
                limit=1,
            )
            if not line:
                line = sale.order_line.filtered(
                    lambda record: (
                        not record.display_type
                        and record.product_id == product
                        and not record.pure_sync_source_line_id
                    )
                )[:1]
                if line:
                    line.sudo().write({
                        "pure_sync_source_database": source_database,
                        "pure_sync_source_line_id": source_line_id,
                    })
            quantity = self._float(
                item.get("qty"),
                "quantity",
                1.0,
            )
            if quantity <= 0:
                raise ValueError(
                    "Quantity must be positive for %s."
                    % product.display_name
                )
            taxes = self._taxes(
                item.get("taxes"),
                country,
            )
            uom_field = (
                "product_uom_id"
                if "product_uom_id" in Line._fields
                else "product_uom"
            )
            tax_field = (
                "tax_ids"
                if "tax_ids" in Line._fields
                else "tax_id"
            )
            values = {
                "product_id": product.id,
                "name": (
                    self._text(item.get("description"))
                    or product.display_name
                ),
                "product_uom_qty": quantity,
                "price_unit": self._float(
                    item.get("price_unit"),
                    "unit price",
                ),
                "discount": self._float(
                    item.get("discount"),
                    "discount",
                ),
                uom_field: product.uom_id.id,
                tax_field: [(6, 0, taxes.ids)],
            }
            if line:
                if sale.state in ("draft", "sent"):
                    line.write(values)
            else:
                if sale.state not in ("draft", "sent"):
                    raise ValueError(
                        "Cannot add missing source line %s to confirmed "
                        "sale order %s."
                        % (source_line_id, sale.name)
                    )
                values.update({
                    "order_id": sale.id,
                    "pure_sync_source_database": source_database,
                    "pure_sync_source_line_id": source_line_id,
                })
                line = Line.create(values)
            synchronized.append(line.id)
        return synchronized

    def _delivered(self, stage_name):
        configured = request.env[
            "ir.config_parameter"
        ].sudo().get_param(
            "pure_sync.delivered_stages",
            "delivered,done,تم التسليم,تم التوصيل",
        )
        names = {
            value.strip().lower()
            for value in configured.split(",")
            if value.strip()
        }
        return self._text(stage_name).lower() in names

    def _stage_record(self, stage_name):
        Picking = request.env["stock.picking"].sudo()
        field = Picking._fields.get("custom_stage_id")
        if (
            not stage_name
            or not field
            or not field.comodel_name
        ):
            return False
        Stage = request.env[field.comodel_name].sudo()
        rec_name = Stage._rec_name or "name"
        return Stage.search(
            [(rec_name, "=ilike", stage_name)],
            limit=1,
        )

    def _update_delivery(
        self,
        sale,
        carrier,
        tracking,
        stage_name,
        order_datetime,
    ):
        pickings = sale.picking_ids.filtered(
            lambda picking: (
                picking.picking_type_id.code == "outgoing"
                and picking.state != "cancel"
            )
        )
        stage = self._stage_record(stage_name)
        for picking in pickings:
            values = {}
            if carrier and "carrier_id" in picking._fields:
                values["carrier_id"] = carrier.id
            if "carrier_tracking_ref" in picking._fields:
                values["carrier_tracking_ref"] = tracking or False
            if stage and "custom_stage_id" in picking._fields:
                values["custom_stage_id"] = stage.id
            if (
                order_datetime
                and picking.state != "done"
            ):
                values["scheduled_date"] = order_datetime
            if values:
                picking.sudo().write(values)
        return pickings, stage

    def _validate_delivery(self, sale, order_datetime):
        validated = []
        pickings = sale.picking_ids.filtered(
            lambda picking: (
                picking.picking_type_id.code == "outgoing"
                and picking.state not in ("done", "cancel")
            )
        )
        for picking in pickings:
            if picking.state == "draft":
                picking.action_confirm()
            if picking.state in ("confirmed", "waiting"):
                picking.action_assign()
            for move in picking.move_ids_without_package.filtered(
                lambda record: (
                    record.state not in ("done", "cancel")
                )
            ):
                if "quantity" in move._fields:
                    move.quantity = move.product_uom_qty
                elif "quantity_done" in move._fields:
                    move.quantity_done = move.product_uom_qty
            result = picking.with_context(
                skip_immediate=True,
                skip_backorder=True,
                cancel_backorder=True,
            ).button_validate()
            if isinstance(result, dict):
                _logger.warning(
                    "PureSync delivery %s returned wizard %s",
                    picking.name,
                    result,
                )
            picking.invalidate_recordset(["state"])
            if picking.state == "done":
                if order_datetime:
                    date_values = {
                        "scheduled_date": order_datetime,
                    }
                    if "date_done" in picking._fields:
                        date_values["date_done"] = order_datetime
                    picking.sudo().write(date_values)
                validated.append(picking.name)
        return validated

    def _invoice_note(self, invoice, note_value):
        note_value = self._text(note_value)
        if (
            not invoice
            or not note_value
            or "x_note" not in invoice._fields
        ):
            return
        field = invoice._fields["x_note"]
        if field.type in ("char", "text", "html"):
            invoice.sudo().write({"x_note": note_value})
            return
        if field.type != "many2one" or not field.comodel_name:
            return
        Note = request.env[field.comodel_name].sudo()
        rec_name = Note._rec_name or "name"
        note = Note.search(
            [(rec_name, "=ilike", note_value)],
            limit=1,
        )
        if not note:
            note = Note.create({rec_name: note_value})
        invoice.sudo().write({"x_note": note.id})

    def _invoice(
        self,
        sale,
        order_datetime,
        invoice_date,
        due_date,
        note_value,
    ):
        invoice = sale.invoice_ids.filtered(
            lambda record: (
                record.move_type == "out_invoice"
                and record.state != "cancel"
            )
        ).sorted(
            key=lambda record: record.id,
            reverse=True,
        )[:1]
        if not invoice:
            sale.invalidate_recordset([
                "invoice_status",
                "invoice_ids",
            ])
            if sale.invoice_status == "to invoice":
                invoice = sale._create_invoices()[:1]
        if not invoice:
            return invoice
        if (
            invoice.state != "draft"
            and invoice.invoice_date
            and invoice.invoice_date != invoice_date
        ):
            raise ValueError(
                "Invoice %s is already posted with date %s. "
                "Reset it to draft before synchronizing the source "
                "invoice date %s."
                % (
                    invoice.display_name,
                    invoice.invoice_date,
                    invoice_date,
                )
            )
        if invoice.state == "draft":
            values = {
                "invoice_date": invoice_date,
                "date": invoice_date,
                "invoice_date_due": due_date or invoice_date,
            }
            if (
                order_datetime
                and "delivery_date" in invoice._fields
            ):
                values["delivery_date"] = order_datetime.date()
            invoice.sudo().write(values)
        self._invoice_note(invoice, note_value)
        return invoice

    def _journal(self, payment_info):
        Journal = request.env["account.journal"].sudo()
        domain = [
            ("type", "in", ["bank", "cash"]),
            ("company_id", "=", request.env.company.id),
            ("active", "=", True),
        ]
        code = self._text(payment_info.get("journal_code"))
        name = self._text(payment_info.get("journal_name"))
        journal = (
            Journal.search(
                domain + [("code", "=ilike", code)],
                limit=1,
            )
            if code
            else Journal
        )
        if not journal and name:
            journal = Journal.search(
                domain + [("name", "=ilike", name)],
                limit=1,
            )
        fallback = request.env[
            "ir.config_parameter"
        ].sudo().get_param(
            "pure_sync.fallback_journal",
            "Mashreq",
        )
        if not journal and fallback:
            journal = Journal.search(
                domain + [("name", "ilike", fallback)],
                limit=1,
            )
        if not journal:
            raise ValueError(
                "Payment journal was not found. Source: %s / %s. "
                "Fallback: %s."
                % (
                    code or "-",
                    name or "-",
                    fallback or "-",
                )
            )
        return journal

    def _register_payment(self, invoice, payment_info):
        Payment = request.env["account.payment"].sudo()
        if (
            not invoice
            or invoice.state != "posted"
            or self._text(
                payment_info.get("payment_state")
            ).lower() != "paid"
        ):
            return Payment
        invoice.invalidate_recordset([
            "payment_state",
            "amount_residual",
        ])
        if (
            invoice.payment_state == "paid"
            or invoice.currency_id.is_zero(
                invoice.amount_residual
            )
        ):
            return Payment
        journal = self._journal(payment_info)
        method = journal.inbound_payment_method_line_ids[:1]
        if not method:
            raise ValueError(
                "Journal %s has no inbound payment method."
                % journal.display_name
            )
        payment_date = self._date(
            payment_info.get("payment_date"),
            "payment_date",
        ) or invoice.invoice_date
        wizard = request.env[
            "account.payment.register"
        ].sudo().with_context(
            active_model="account.move",
            active_ids=invoice.ids,
        )
        payment = wizard.create({
            "journal_id": journal.id,
            "payment_date": payment_date,
            "amount": invoice.amount_residual,
            "payment_method_line_id": method.id,
        })._create_payments()
        return payment[:1]

    def _sale(self, data, source_database, source_order_id):
        Sale = request.env["sale.order"].sudo()
        reference = self._text(data.get("reference"))
        sale = Sale.search(
            [
                ("company_id", "=", request.env.company.id),
                ("pure_sync_source_database", "=", source_database),
                ("pure_sync_source_order_id", "=", source_order_id),
            ],
            limit=1,
        )
        if not sale:
            sale = Sale.search(
                [
                    ("company_id", "=", request.env.company.id),
                    "|",
                    ("name", "=", reference),
                    ("client_order_ref", "=", reference),
                ],
                limit=1,
            )
        return sale

    @http.route(
        "/pure_sync/api/v1/ping",
        type="jsonrpc",
        auth="user",
        methods=["POST"],
        csrf=False,
    )
    def ping(self, **data):
        try:
            self._check_access()
            return {
                "success": True,
                "message": "PureSync connection is ready.",
                "database": request.env.cr.dbname,
                "company": request.env.company.display_name,
                "version": "19.0.1.0.5",
            }
        except Exception as error:
            _logger.warning("PureSync ping rejected: %s", error)
            return {
                "success": False,
                "message": str(error),
            }

    @http.route(
        "/pure_sync/api/v1/sales",
        type="jsonrpc",
        auth="user",
        methods=["POST"],
        csrf=False,
    )
    def sync_sale(self, **data):
        reference = "Unknown"
        source_database = ""
        source_order_id = 0
        sale = request.env["sale.order"].browse()
        try:
            self._check_access()
            if isinstance(data.get("params"), dict):
                data = data["params"]
            reference = self._text(data.get("reference"))
            source_database = self._text(
                data.get("source_database")
            )
            source_order_id = int(
                data.get("source_order_id") or 0
            )
            lines = data.get("lines") or []
            if not reference:
                raise ValueError("Reference is required.")
            if not source_database:
                raise ValueError("Source database is required.")
            if not source_order_id:
                raise ValueError("Source order ID is required.")
            if not isinstance(lines, list) or not lines:
                raise ValueError("Order lines are required.")

            order_datetime = self._datetime(
                data.get("date_order"),
                "date_order",
            ) or fields.Datetime.now()
            payment_info = (
                data.get("payment_info")
                if isinstance(
                    data.get("payment_info"),
                    dict,
                )
                else {}
            )
            invoice_date = self._date(
                payment_info.get("invoice_date"),
                "invoice_date",
            ) or order_datetime.date()
            due_date = self._date(
                payment_info.get("invoice_due_date"),
                "invoice_due_date",
            ) or invoice_date
            country = self._country(data)
            carrier = self._carrier(
                data.get("shipping_company")
            )
            pricelist = self._pricelist(
                data.get("currency")
            )
            sale = self._sale(
                data,
                source_database,
                source_order_id,
            )
            new_sale = not bool(sale)
            if not sale:
                partner = self._partner(data, country)
                sale_values = {
                    "name": reference,
                    "partner_id": partner.id,
                    "partner_invoice_id": partner.id,
                    "partner_shipping_id": partner.id,
                    "client_order_ref": reference,
                    "date_order": order_datetime,
                    "carrier_id": (
                        carrier.id if carrier else False
                    ),
                    "note": (
                        self._text(data.get("note"))
                        or False
                    ),
                    "pure_sync_source_database": source_database,
                    "pure_sync_source_order_id": source_order_id,
                }
                if pricelist:
                    sale_values["pricelist_id"] = pricelist.id
                sale = request.env[
                    "sale.order"
                ].sudo().create(sale_values)
            else:
                values = {}
                if sale.name != reference:
                    values["name"] = reference
                if sale.client_order_ref != reference:
                    values["client_order_ref"] = reference
                if not sale.pure_sync_source_database:
                    values["pure_sync_source_database"] = source_database
                if not sale.pure_sync_source_order_id:
                    values["pure_sync_source_order_id"] = source_order_id
                if carrier:
                    values["carrier_id"] = carrier.id
                if (
                    pricelist
                    and sale.pricelist_id != pricelist
                    and sale.state in ("draft", "sent")
                ):
                    values["pricelist_id"] = pricelist.id
                note = self._text(data.get("note"))
                if note:
                    values["note"] = note
                if sale.date_order != order_datetime:
                    values["date_order"] = order_datetime
                if values:
                    sale.write(values)

            synchronized_line_ids = self._sync_lines(
                sale,
                lines,
                country,
                source_database,
            )
            stage_name = self._text(
                data.get("delivery_stage")
            )
            tracking = self._text(
                data.get("tracking_reference")
            )
            delivered = self._delivered(stage_name)
            source_sale_state = self._text(
                data.get("sale_state")
            )
            if (
                source_sale_state in ("sale", "done")
                or delivered
            ) and sale.state in ("draft", "sent"):
                sale.action_confirm()

            pickings, stage = self._update_delivery(
                sale,
                carrier,
                tracking,
                stage_name,
                order_datetime,
            )
            validated = []
            invoice = request.env["account.move"].browse()
            payment = request.env["account.payment"].browse()
            if delivered:
                if sale.state in ("draft", "sent"):
                    sale.action_confirm()
                validated = self._validate_delivery(
                    sale,
                    order_datetime,
                )
                invoice = self._invoice(
                    sale,
                    order_datetime,
                    invoice_date,
                    due_date,
                    data.get("invoice_note"),
                )
                if (
                    invoice
                    and invoice.state == "draft"
                    and self._param_bool(
                        "pure_sync.post_invoices",
                        True,
                    )
                ):
                    invoice.action_post()
                if self._param_bool(
                    "pure_sync.register_payments",
                    True,
                ):
                    payment = self._register_payment(
                        invoice,
                        payment_info,
                    )

            pickings, final_stage = self._update_delivery(
                sale,
                carrier,
                tracking,
                stage_name,
                order_datetime,
            )
            if final_stage:
                stage = final_stage
            message = (
                "Sale order created and synchronized successfully."
                if new_sale
                else "Sale order updated successfully."
            )
            request.env["pure.sync.log"].create_entry(
                reference=reference,
                direction="incoming",
                status="success",
                sale_order=sale,
                source_database=source_database,
                source_order_id=source_order_id,
                message=message,
                request_payload=data,
                response_payload={
                    "sale_id": sale.id,
                    "invoice_id": (
                        invoice.id if invoice else False
                    ),
                    "payment_id": (
                        payment.id if payment else False
                    ),
                },
            )
            return {
                "success": True,
                "message": message,
                "sale_id": sale.id,
                "sale_name": sale.name,
                "new_sale": new_sale,
                "line_ids": synchronized_line_ids,
                "picking_names": pickings.mapped("name"),
                "validated_pickings": validated,
                "tracking_reference": tracking,
                "delivery_stage_found": bool(stage),
                "invoice_id": invoice.id if invoice else False,
                "invoice_name": (
                    invoice.name if invoice else False
                ),
                "invoice_date": (
                    fields.Date.to_string(
                        invoice.invoice_date
                    )
                    if invoice and invoice.invoice_date
                    else False
                ),
                "invoice_state": (
                    invoice.state if invoice else False
                ),
                "invoice_payment_state": (
                    invoice.payment_state
                    if invoice
                    else False
                ),
                "payment_id": payment.id if payment else False,
                "carrier_found": bool(carrier),
                "uae_tax_applied": bool(
                    country and country.code == "AE"
                ),
            }
        except Exception as error:
            _logger.exception(
                "PureSync incoming synchronization failed"
            )
            sale_id = sale.id if sale else False
            request.env.cr.rollback()
            request.env.invalidate_all()
            sale = (
                request.env["sale.order"].browse(sale_id).exists()
                if sale_id
                else request.env["sale.order"].browse()
            )
            request.env["pure.sync.log"].create_entry(
                reference=reference,
                direction="incoming",
                status="failed",
                sale_order=sale,
                source_database=source_database,
                source_order_id=source_order_id,
                message=str(error),
                request_payload=data,
            )
            return {
                "success": False,
                "message": str(error),
            }
