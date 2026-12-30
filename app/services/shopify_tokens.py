#app/services/shopify_tokens.py
import json, os, urllib.request

def fresh_token(shop: str) -> str:
    req = urllib.request.Request(
        f"{os.environ['SHOPIFY_APP_URL'].rstrip('/')}/internal/shop-token",
        data=json.dumps({"shop": shop}).encode(), method="POST",
        headers={"Content-Type": "application/json",
                 "x-internal-secret": os.environ["INTERNAL_API_SECRET"]},
    )
    with urllib.request.urlopen(req, timeout=20) as res:
        return json.load(res)["access_token"]