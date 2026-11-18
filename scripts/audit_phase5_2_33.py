import os
import json
import hashlib
from decimal import Decimal, ROUND_HALF_UP

REPO_ROOT = "/home/vishal-rajbans/STOCK_MODEL/Stock_Bot"
DOCS_DIR = os.path.join(REPO_ROOT, "docs")
os.makedirs(DOCS_DIR, exist_ok=True)

def r2(d):
    return d.quantize(Decimal('0.01'), rounding=ROUND_HALF_UP)

def r4(d):
    return d.quantize(Decimal('0.0001'), rounding=ROUND_HALF_UP)

def r0(d):
    return d.quantize(Decimal('1'), rounding=ROUND_HALF_UP)

print("Starting Phase 5.2.33 Independent Audit and Reconstruction...")
