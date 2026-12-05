#!/usr/bin/env python3
"""Read-only backup of the jonsarkin.com Shopify store.

Writes one JSON file per resource (shop, products, collections, customers,
orders, pages, blogs with articles, URL redirects, menus) plus
customers.csv for the mailing list. Uses only GraphQL queries: no mutations.

Usage: python3 scripts/shopify-backup.py <output dir>
Creds: SHOPIFY_CLIENT_ID / SHOPIFY_SECRET in shopify/.env (main checkout).
The output holds customer personal data: write it outside this repo.
"""

import csv
import http.client
import json
import os
import sys
import time
import urllib.parse
import urllib.request

STORE = "jonsarkin.myshopify.com"
API = f"https://{STORE}/admin/api/2025-01/graphql.json"


def load_env():
    path = os.path.join(os.path.dirname(__file__), "..", "shopify", ".env")
    env = {}
    with open(path) as f:
        for line in f:
            if "=" in line:
                k, v = line.strip().split("=", 1)
                env[k] = v.strip().strip('"')
    return env


def get_token(env):
    body = urllib.parse.urlencode({
        "grant_type": "client_credentials",
        "client_id": env["SHOPIFY_CLIENT_ID"],
        "client_secret": env["SHOPIFY_SECRET"],
    }).encode()
    req = urllib.request.Request(f"https://{STORE}/admin/oauth/access_token", data=body)
    with urllib.request.urlopen(req) as resp:
        return json.loads(resp.read())["access_token"]


def gql(token, query, variables=None):
    payload = json.dumps({"query": query, "variables": variables or {}}).encode()
    for attempt in range(5):
        req = urllib.request.Request(API, data=payload, headers={
            "X-Shopify-Access-Token": token, "Content-Type": "application/json"})
        try:
            with urllib.request.urlopen(req) as resp:
                data = json.loads(resp.read())
        except http.client.IncompleteRead:
            time.sleep(2 ** attempt)
            continue
        errors = data.get("errors")
        if errors and any(e.get("extensions", {}).get("code") == "THROTTLED" for e in errors):
            time.sleep(2 ** attempt)
            continue
        if errors:
            raise SystemExit(f"GraphQL error: {json.dumps(errors)[:800]}")
        return data["data"]
    raise SystemExit("GraphQL: throttled or truncated after 5 attempts")


def fetch_all(token, root, fields, page_size=10):
    """Page through a top-level connection and return every node."""
    query = f"""query($cursor: String) {{
      {root}(first: {page_size}, after: $cursor) {{
        pageInfo {{ hasNextPage endCursor }}
        nodes {{ {fields} }}
      }}
    }}"""
    nodes, cursor = [], None
    while True:
        conn = gql(token, query, {"cursor": cursor})[root]
        nodes.extend(conn["nodes"])
        if not conn["pageInfo"]["hasNextPage"]:
            return nodes
        cursor = conn["pageInfo"]["endCursor"]


SHOP = """shop {
  name email contactEmail createdAt currencyCode
  plan { displayName }
  primaryDomain { host url sslEnabled }
  billingAddress { company city provinceCode countryCodeV2 }
}"""

RESOURCES = {
    "products": """id handle title status createdAt updatedAt publishedAt
      vendor productType tags descriptionHtml onlineStoreUrl
      seo { title description }
      variants(first: 10) { nodes { id sku title price inventoryQuantity } }
      media(first: 20) { nodes { ... on MediaImage { image { url altText width height } } } }
      metafields(first: 50) { nodes { namespace key type value } }
      collections(first: 20) { nodes { handle } }""",
    "collections": """id handle title descriptionHtml updatedAt sortOrder
      ruleSet { appliedDisjunctively rules { column relation condition } }
      products(first: 250) { nodes { handle } }""",
    "customers": """id email firstName lastName phone createdAt updatedAt tags note
      state verifiedEmail numberOfOrders amountSpent { amount currencyCode }
      emailMarketingConsent { marketingState marketingOptInLevel consentUpdatedAt }
      defaultAddress { company address1 address2 city provinceCode zip countryCodeV2 phone }""",
    "orders": """id name createdAt processedAt cancelledAt closedAt
      displayFinancialStatus displayFulfillmentStatus note tags
      customer { id email firstName lastName }
      totalPriceSet { shopMoney { amount currencyCode } }
      subtotalPriceSet { shopMoney { amount } }
      totalTaxSet { shopMoney { amount } }
      totalShippingPriceSet { shopMoney { amount } }
      totalDiscountsSet { shopMoney { amount } }
      paymentGatewayNames
      shippingAddress { name company address1 address2 city provinceCode zip countryCodeV2 phone }
      lineItems(first: 50) { nodes { sku title quantity originalUnitPriceSet { shopMoney { amount } } } }
      transactions(first: 20) { kind status gateway processedAt amountSet { shopMoney { amount currencyCode } } }""",
    "pages": """id handle title isPublished publishedAt createdAt updatedAt
      templateSuffix body""",
    "urlRedirects": "id path target",
    "menus": """id handle title items { title url type items { title url type items { title url type } } }""",
}

BLOGS = """id handle title
  articles(first: 250) { nodes {
    id handle title isPublished publishedAt createdAt updatedAt tags
    author { name } summary body image { url altText }
  } }"""


def write_json(out, name, data):
    path = os.path.join(out, f"{name}.json")
    with open(path, "w") as f:
        json.dump(data, f, indent=2, ensure_ascii=False)
    count = len(data) if isinstance(data, list) else 1
    print(f"  {name}: {count}")


def write_customers_csv(out, customers):
    path = os.path.join(out, "customers.csv")
    cols = ["email", "first_name", "last_name", "marketing_state",
            "opt_in_level", "consent_updated_at", "created_at", "orders", "tags"]
    with open(path, "w", newline="") as f:
        w = csv.writer(f)
        w.writerow(cols)
        for c in customers:
            consent = c.get("emailMarketingConsent") or {}
            w.writerow([c.get("email") or "", c.get("firstName") or "", c.get("lastName") or "",
                        consent.get("marketingState") or "", consent.get("marketingOptInLevel") or "",
                        consent.get("consentUpdatedAt") or "", c.get("createdAt") or "",
                        c.get("numberOfOrders") or "", ";".join(c.get("tags") or [])])


def main():
    if len(sys.argv) != 2:
        raise SystemExit("usage: shopify-backup.py <output dir>")
    out = sys.argv[1]
    os.makedirs(out, exist_ok=True)
    token = get_token(load_env())

    write_json(out, "shop", gql(token, "{ " + SHOP + " }")["shop"])
    results = {}
    for root, fields in RESOURCES.items():
        results[root] = fetch_all(token, root, fields)
        write_json(out, root, results[root])
    write_json(out, "blogs", fetch_all(token, "blogs", BLOGS, page_size=2))
    write_customers_csv(out, results["customers"])


if __name__ == "__main__":
    main()
