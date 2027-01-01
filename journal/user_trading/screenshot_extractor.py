"""Intelligent Trade Screenshot Extractor for Brokerage Reports & Order History.

Extracts trade execution details from screenshots of brokers (Groww, Zerodha Kite,
Upstox, Angel One, etc.) using OCR and structured pattern matching.
"""

from __future__ import annotations

from datetime import datetime, timezone
import hashlib
import io
import logging
from pathlib import Path
import re
from typing import Any
from uuid import uuid4

from journal.user_trading.models import ExtractedField, ScreenshotExtraction

logger = logging.getLogger(__name__)

# Common NSE top symbols for pattern biasing
KNOWN_NSE_SYMBOLS = frozenset({
    "RELIANCE", "TCS", "INFY", "HDFCBANK", "ICICIBANK", "SBIN", "BHARTIARTL",
    "ITC", "KOTAKBANK", "LT", "HINDUNILVR", "AXISBANK", "BAJFINANCE", "MARUTI",
    "TATAMOTORS", "SUNPHARMA", "NTPC", "TITAN", "POWERGRID", "TATASTEEL",
    "ASIANPAINT", "ADANIENT", "COALINDIA", "BAJAJFINSV", "WIPRO", "HCLTECH",
    "ULTRACEMCO", "BPCL", "ONGC", "JSWSTEEL", "DRREDDY", "GRASIM", "CIPLA",
    "HEROMOTOCO", "EICHERMOT", "DIVISLAB", "APOLLOHOSP", "INDUSINDBK", "TECHM",
    "TATACONSUM", "NESTLEIND", "BRITANNIA", "ADANIPORTS", "HINDALCO", "SBILIFE",
})


class TradeScreenshotExtractor:
    """Extracts structured trade execution data from broker screenshots."""

    def __init__(self) -> None:
        self._tesseract_available = self._check_tesseract()

    @staticmethod
    def _check_tesseract() -> bool:
        try:
            import pytesseract
            from PIL import Image  # noqa: F401
            pytesseract.get_tesseract_version()
            return True
        except Exception:
            return False

    def extract_from_bytes(
        self,
        image_bytes: bytes,
        filename: str = "screenshot.png",
    ) -> ScreenshotExtraction:
        """Extract trade fields from raw image bytes."""
        sha = hashlib.sha256(image_bytes).hexdigest()
        now_iso = datetime.now(timezone.utc).isoformat()

        raw_text = ""
        if self._tesseract_available:
            try:
                from PIL import Image
                img = Image.open(io.BytesIO(image_bytes))
                import pytesseract
                raw_text = pytesseract.image_to_string(img)
            except Exception as exc:
                logger.warning("OCR failed on image bytes: %s", exc)

        return self.extract_from_text(raw_text, screenshot_hash=sha, filename=filename, timestamp=now_iso)

    def extract_from_text(
        self,
        text: str,
        screenshot_hash: str = "",
        filename: str = "screenshot.png",
        timestamp: str | None = None,
    ) -> ScreenshotExtraction:
        """Parse structured trade fields from OCR extracted text."""
        now_iso = timestamp or datetime.now(timezone.utc).isoformat()
        sha = screenshot_hash or hashlib.sha256(text.encode("utf-8")).hexdigest()
        lines = [line.strip() for line in text.splitlines() if line.strip()]

        # 1. Broker Detection
        broker = "Groww"
        for line in lines:
            line_up = line.upper()
            if "GROWW" in line_up:
                broker = "Groww"
                break
            elif "ZERODHA" in line_up or "KITE" in line_up:
                broker = "Zerodha Kite"
                break
            elif "UPSTOX" in line_up:
                broker = "Upstox"
                break
            elif "ANGEL" in line_up:
                broker = "Angel One"
                break

        # 2. Symbol Extraction
        detected_sym = None
        sym_line = ""
        sym_conf = 0.0

        for line in lines:
            # Check known symbols
            words = re.findall(r"\b[A-Z]{3,12}\b", line.upper())
            for w in words:
                if w in KNOWN_NSE_SYMBOLS:
                    detected_sym = w
                    sym_line = line
                    sym_conf = 0.95
                    break
            if detected_sym:
                break

        if not detected_sym:
            # Generic ticker pattern: 3-10 capital letters with EQ/NSE
            match = re.search(r"\b([A-Z]{3,10})(?:\s*[-:]?\s*(?:EQ|NSE))?\b", text)
            if match:
                cand = match.group(1).upper()
                if cand not in {"BUY", "SELL", "ORDER", "TRADE", "GROWW", "ZERODHA", "KITE", "STATUS", "SHARES", "TOTAL"}:
                    detected_sym = cand
                    sym_line = match.group(0)
                    sym_conf = 0.60

        # 3. Direction Extraction
        direction = "BUY"
        dir_conf = 0.5
        dir_line = ""
        for line in lines:
            line_up = line.upper()
            if re.search(r"\b(BUY|LONG|BOUGHT)\b", line_up):
                direction = "BUY"
                dir_conf = 0.90
                dir_line = line
                break
            elif re.search(r"\b(SELL|SHORT|SOLD)\b", line_up):
                direction = "SHORT"
                dir_conf = 0.90
                dir_line = line
                break

        # 4. Entry Price Extraction
        entry_price = None
        entry_conf = 0.0
        entry_line = ""
        # Patterns like: "Avg price: ₹450.50", "Buy avg: 450.50", "Bought at: 450.50", "Price ₹450.50"
        for line in lines:
            m = re.search(r"(?:AVG|BUY|BOUGHT|ENTRY|EXECUTION)?\s*(?:PRICE|AT|AVG)?\s*[:\-]?\s*₹?\s*(\d{1,6}(?:\.\d{1,2})?)", line, re.I)
            if m and any(k in line.upper() for k in ("AVG", "BUY", "BOUGHT", "ENTRY", "PRICE", "@", "₹")):
                try:
                    val = float(m.group(1))
                    if val > 1.0:
                        entry_price = val
                        entry_conf = 0.85
                        entry_line = line
                        break
                except ValueError:
                    pass

        # 5. Exit Price Extraction
        exit_price = None
        exit_conf = 0.0
        exit_line = ""
        for line in lines:
            m = re.search(r"(?:SELL|SOLD|EXIT)\s*(?:PRICE|AT|AVG)?\s*[:\-]?\s*₹?\s*(\d{1,6}(?:\.\d{1,2})?)", line, re.I)
            if m:
                try:
                    val = float(m.group(1))
                    if val > 1.0:
                        exit_price = val
                        exit_conf = 0.85
                        exit_line = line
                        break
                except ValueError:
                    pass

        # 6. Quantity Extraction
        quantity = None
        qty_conf = 0.0
        qty_line = ""
        for line in lines:
            m = re.search(r"(?:QTY|QUANTITY|SHARES)\s*[:\-]?\s*(\d+)", line, re.I)
            if m:
                try:
                    val = float(m.group(1))
                    if val > 0:
                        quantity = val
                        qty_conf = 0.90
                        qty_line = line
                        break
                except ValueError:
                    pass

        # 7. Realized P&L
        realized_pnl = None
        pnl_conf = 0.0
        pnl_line = ""
        for line in lines:
            m = re.search(r"(?:P&L|PNL|RETURNS?|PROFIT|LOSS)\s*[:\-]?\s*([+\-]?\s*₹?\s*[\d,]+(?:\.\d{1,2})?)", line, re.I)
            if m:
                raw_val = m.group(1).replace("₹", "").replace(",", "").replace(" ", "")
                try:
                    val = float(raw_val)
                    realized_pnl = val
                    pnl_conf = 0.85
                    pnl_line = line
                    break
                except ValueError:
                    pass

        # 8. Stop Loss & Target
        stop_loss = None
        sl_conf = 0.0
        sl_line = ""
        target = None
        tgt_conf = 0.0
        tgt_line = ""
        for line in lines:
            m_sl = re.search(r"\b(?:SL|STOP|STOPLOSS)\s*[:\-]?\s*₹?\s*(\d{1,6}(?:\.\d{1,2})?)", line, re.I)
            if m_sl:
                try:
                    stop_loss = float(m_sl.group(1))
                    sl_conf = 0.80
                    sl_line = line
                except ValueError:
                    pass
            m_tgt = re.search(r"\b(?:TARGET|TGT)\s*[:\-]?\s*₹?\s*(\d{1,6}(?:\.\d{1,2})?)", line, re.I)
            if m_tgt:
                try:
                    target = float(m_tgt.group(1))
                    tgt_conf = 0.80
                    tgt_line = line
                except ValueError:
                    pass

        # 9. Charges
        charges = None
        charges_conf = 0.0
        charges_line = ""
        for line in lines:
            m_c = re.search(r"(?:CHARGES|BROKERAGE|TAXES?)\s*[:\-]?\s*₹?\s*(\d{1,4}(?:\.\d{1,2})?)", line, re.I)
            if m_c:
                try:
                    charges = float(m_c.group(1))
                    charges_conf = 0.80
                    charges_line = line
                    break
                except ValueError:
                    pass

        # Date & Timestamps
        date_str = datetime.now(timezone.utc).strftime("%Y-%m-%d")
        date_conf = 0.70
        date_line = ""
        for line in lines:
            m_date = re.search(r"\b(\d{1,2}\s+[A-Za-z]{3}\s+\d{4}|\d{4}-\d{2}-\d{2}|\d{2}/\d{2}/\d{4})\b", line)
            if m_date:
                date_str = m_date.group(1)
                date_conf = 0.90
                date_line = line
                break

        missing = []
        if not detected_sym:
            missing.append("symbol")
        if entry_price is None:
            missing.append("actual_entry_price")
        if quantity is None:
            missing.append("quantity")

        confidences = [sym_conf, dir_conf, entry_conf or 0.2, qty_conf or 0.2]
        overall_conf = round(sum(confidences) / len(confidences), 2)
        needs_conf = bool(missing or overall_conf < 0.75)

        ext_id = f"EXT-{uuid4().hex[:10]}"

        return ScreenshotExtraction(
            extraction_id=ext_id,
            screenshot_hash=sha,
            filename=filename,
            extracted_at=now_iso,
            broker_detected=broker,
            trading_date=ExtractedField("trading_date", date_str, date_conf, date_line or "Current Session"),
            symbol=ExtractedField("symbol", detected_sym or "UNKNOWN", sym_conf, sym_line or "Not recognized"),
            exchange=ExtractedField("exchange", "NSE", 0.90, "Default Indian Equity Exchange"),
            direction=ExtractedField("direction", direction, dir_conf, dir_line or "Inferred BUY"),
            actual_entry_price=ExtractedField("actual_entry_price", entry_price, entry_conf, entry_line or "Missing entry"),
            actual_exit_price=ExtractedField("actual_exit_price", exit_price, exit_conf, exit_line or "No exit observed"),
            quantity=ExtractedField("quantity", quantity, qty_conf, qty_line or "Missing quantity"),
            stop_loss=ExtractedField("stop_loss", stop_loss, sl_conf, sl_line or "None"),
            target=ExtractedField("target", target, tgt_conf, tgt_line or "None"),
            entry_timestamp=ExtractedField("entry_timestamp", now_iso, 0.70, "Session timestamp"),
            exit_timestamp=ExtractedField("exit_timestamp", None, 0.0, ""),
            charges=ExtractedField("charges", charges or 0.0, charges_conf, charges_line or "Default 0.0"),
            realized_pnl=ExtractedField("realized_pnl", realized_pnl, pnl_conf, pnl_line or "Calculated"),
            overall_confidence=overall_conf,
            needs_confirmation=needs_conf,
            missing_fields=tuple(missing),
        )
