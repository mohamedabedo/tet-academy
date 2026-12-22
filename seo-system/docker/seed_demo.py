"""First-run seed: the agency, its reviewer, and the three real stores used in v1 (D-085).

    docker compose run --rm admin python docker/seed_demo.py --reviewer-name "..." --reviewer-email "..."

Does nothing when the agency already has clients. Each store gets the default question set
in its own dialect (Egyptian for the Shopify store, Saudi for Salla and Zid).
"""
import argparse
import os

import psycopg

from seo_worker.cli import seed_client

STORES = [
    dict(client="ساب فيت وير", site="https://www.sapfitwear.com/", brand_domain="sapfitwear.com",
         brand_terms="SAP Fitwear,sapfitwear,SAP Fit Wear,ساب فيت وير,ساب فيتوير", market="eg",
         dialect="egyptian", category="ملابس رياضية", product="شورت جيم رجالي", city="مصر"),
    dict(client="بيت التمر والقهوة", site="https://salla.sa/baytaltmar.com",
         brand_domain="salla.sa/baytaltmar.com", brand_terms="بيت التمر والقهوة,بيت التمر",
         market="sa", dialect="saudi", category="تمور وقهوة", product="تمر سكري", city="السعودية"),
    dict(client="محامص أسطورة البن العربي", site="https://qharft.zid.store/",
         brand_domain="qharft.zid.store", brand_terms="أسطورة البن العربي,محامص أسطورة البن",
         market="sa", dialect="saudi", category="محامص قهوة", product="قهوة سعودية", city="السعودية"),
]


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--tenant", default=os.environ.get("AGENCY_NAME") or "الوكالة")
    ap.add_argument("--reviewer-name", required=True)
    ap.add_argument("--reviewer-email", required=True)
    a = ap.parse_args()
    with psycopg.connect(os.environ["MIGRATOR_DSN"]) as c:
        n = c.execute("select count(*) from clients c join tenants t on t.id = c.tenant_id"
                      " where t.name = %s", (a.tenant,)).fetchone()[0]
    if n:
        print(f"{n} clients already exist; nothing seeded.")
        return
    for s in STORES:
        seed_client(argparse.Namespace(tenant=a.tenant, reviewer_name=a.reviewer_name,
                                       reviewer_email=a.reviewer_email, **s))


if __name__ == "__main__":
    main()
