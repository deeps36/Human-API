"""Generator for the invented golden dataset and seed threads (all data is synthetic).

Usage: python evals/generate_golden.py <out_dir>
Writes <out_dir>/golden_v1.json and <out_dir>/seed_threads.json. The committed copies
live in evals/data/golden_v1.json and src/human_api/data/seed_threads.json.
"""

import json
import sys

OUT = sys.argv[1]
REQ = {
    "production_incident": ["service", "environment", "since_when", "user_impact", "owner"],
    "bug_report": ["service_or_feature", "environment", "steps_to_reproduce", "expected", "actual"],
    "feature_request": ["problem_statement", "who_it_helps", "desired_outcome"],
}
OPT = {
    "production_incident": ["error_message", "steps_to_reproduce"],
    "bug_report": ["error_message", "frequency"],
    "feature_request": ["examples", "priority_reason"],
}
ENVS = {"production", "staging", "uat", "qa", "development", "local"}
PI, BR, FR = "production_incident", "bug_report", "feature_request"

seeds = [
    dict(
        id="seed-01",
        title="Card payments failing with 502 in production",
        status="open",
        issue_type=PI,
        text="payments-api is returning 502 errors in production since 9am. All card checkouts fail for customers. Payments team is investigating.",
        facts=dict(
            service="payments-api",
            environment="production",
            since_when="since 9am",
            user_impact="all card checkouts fail",
            owner="payments team",
            error_message="502 errors",
        ),
    ),
    dict(
        id="seed-02",
        title="Promo codes not applied at checkout in staging",
        status="open",
        issue_type=BR,
        text="In staging, entering a valid promo code at checkout shows 'Code applied' but the total does not change. Steps: add any item, go to checkout, enter SAVE10, click Apply. Expected the total to drop by 10%, but it stays the same.",
        facts=dict(
            service_or_feature="checkout",
            environment="staging",
            steps_to_reproduce="add any item, go to checkout, enter SAVE10, click Apply",
            expected="the total to drop by 10%",
            actual="it stays the same",
        ),
    ),
    dict(
        id="seed-03",
        title="Login timeouts on auth-service in production",
        status="open",
        issue_type=PI,
        text="auth-service login requests are timing out in production since 07:30. Roughly a third of users cannot sign in. Identity team owns it.",
        facts=dict(
            service="auth-service",
            environment="production",
            since_when="since 07:30",
            user_impact="roughly a third of users cannot sign in",
            owner="identity team",
        ),
    ),
    dict(
        id="seed-04",
        title="search-api returns deleted products after reindex",
        status="open",
        issue_type=BR,
        text="On production, search-api keeps returning products that were deleted yesterday. Steps: delete a product in admin, wait for reindex, search its name. Expected no results, actual the deleted product still appears.",
        facts=dict(
            service_or_feature="search-api",
            environment="production",
            steps_to_reproduce="delete a product in admin, wait for reindex, search its name",
            expected="no results",
            actual="the deleted product still appears",
        ),
    ),
    dict(
        id="seed-05",
        title="Push notifications delayed by hours",
        status="open",
        issue_type=PI,
        text="Push notifications in production are arriving 2-3 hours late since Monday. Users miss order-shipped alerts. Messaging team owns notifications.",
        facts=dict(
            service="notifications",
            environment="production",
            since_when="since Monday",
            user_impact="users miss order-shipped alerts",
            owner="messaging team",
        ),
    ),
    dict(
        id="seed-06",
        title="Invoice PDFs missing VAT line",
        status="open",
        issue_type=BR,
        text="billing generates invoice PDFs without the VAT line in production. Steps: place an order with a UK address, download the invoice PDF. Expected a VAT line, actual only the subtotal and total.",
        facts=dict(
            service_or_feature="billing invoice PDFs",
            environment="production",
            steps_to_reproduce="place an order with a UK address, download the invoice PDF",
            expected="a VAT line",
            actual="only the subtotal and total",
        ),
    ),
    dict(
        id="seed-07",
        title="New orders stuck in processing",
        status="open",
        issue_type=PI,
        text="orders service in production: new orders have been stuck in 'processing' since 11:00. Customers are charged but get no confirmation. Fulfilment team is the owner.",
        facts=dict(
            service="orders service",
            environment="production",
            since_when="since 11:00",
            user_impact="customers are charged but get no confirmation",
            owner="fulfilment team",
        ),
    ),
    dict(
        id="seed-08",
        title="Android app crashes on launch after 4.2 update",
        status="open",
        issue_type=BR,
        text="The mobile app crashes on launch on Android 14 after updating to version 4.2 (production build). Steps: install 4.2 on an Android 14 device, open the app. Expected the home screen, actual it closes immediately.",
        facts=dict(
            service_or_feature="mobile app",
            environment="production",
            steps_to_reproduce="install 4.2 on an Android 14 device, open the app",
            expected="the home screen",
            actual="it closes immediately",
        ),
    ),
    dict(
        id="seed-09",
        title="Bulk export users from admin dashboard",
        status="open",
        issue_type=FR,
        text="Support leads have to export users one page at a time from the admin dashboard, which takes hours. This would help support leads. Desired outcome: a bulk CSV export of all filtered users.",
        facts=dict(
            problem_statement="export users one page at a time from the admin dashboard, which takes hours",
            who_it_helps="support leads",
            desired_outcome="a bulk CSV export of all filtered users",
        ),
    ),
    dict(
        id="seed-10",
        title="Quiet hours for notifications",
        status="open",
        issue_type=FR,
        text="Users get promotional notifications at night and complain. It would help all mobile users. Desired outcome: a quiet hours setting that holds non-urgent notifications overnight.",
        facts=dict(
            problem_statement="users get promotional notifications at night and complain",
            who_it_helps="all mobile users",
            desired_outcome="a quiet hours setting that holds non-urgent notifications overnight",
        ),
    ),
    dict(
        id="seed-11",
        title="Refunds double-processed by payments-api",
        status="resolved",
        issue_type=PI,
        text="payments-api processed some refunds twice in production since last night's deploy. About 40 customers were refunded double. Payments team owns it.",
        facts=dict(
            service="payments-api",
            environment="production",
            since_when="since last night's deploy",
            user_impact="about 40 customers were refunded double",
            owner="payments team",
        ),
    ),
    dict(
        id="seed-12",
        title="Password reset emails not sent in staging",
        status="resolved",
        issue_type=BR,
        text="In staging, password reset emails are never sent. Steps: click 'Forgot password', enter a registered email, submit. Expected an email within a minute, actual nothing arrives.",
        facts=dict(
            service_or_feature="password reset",
            environment="staging",
            steps_to_reproduce="click 'Forgot password', enter a registered email, submit",
            expected="an email within a minute",
            actual="nothing arrives",
        ),
    ),
    dict(
        id="seed-13",
        title="search-api down with 503s",
        status="resolved",
        issue_type=PI,
        text="search-api is returning 503 for every query in production since 16:00. Customers cannot search the catalogue. Search team owns it.",
        facts=dict(
            service="search-api",
            environment="production",
            since_when="since 16:00",
            user_impact="customers cannot search the catalogue",
            owner="search team",
            error_message="503",
        ),
    ),
    dict(
        id="seed-14",
        title="Address autocomplete missing at checkout in uat",
        status="resolved",
        issue_type=BR,
        text="In uat, the address autocomplete at checkout does not show suggestions. Steps: go to checkout, type '12 Maple' in the address field. Expected suggestions, actual an empty dropdown.",
        facts=dict(
            service_or_feature="address autocomplete at checkout",
            environment="uat",
            steps_to_reproduce="go to checkout, type '12 Maple' in the address field",
            expected="suggestions",
            actual="an empty dropdown",
        ),
    ),
]

# (category, issue_type, messages[(author, text)], fields, duplicate_of, conflicts)
C = []


def case(cat, it, msgs, fields, dup=None, conflicts=()):
    C.append((cat, it, msgs, fields, dup, list(conflicts)))


# ---------------- vague ----------------
case("vague", PI, [("maya", "payments are failing, can someone look?")], dict(service="payments"))
case(
    "vague",
    PI,
    [("sam", "Customers are complaining they can't log in.")],
    dict(service="login", user_impact="customers can't log in"),
)
case(
    "vague", BR, [("lee", "The search page looks broken.")], dict(service_or_feature="search page")
)
case(
    "vague",
    PI,
    [("tom", "Something is wrong in production, error rates are spiking.")],
    dict(environment="production"),
)
case(
    "vague",
    BR,
    [("sam", "A customer says their invoice total is wrong.")],
    dict(service_or_feature="invoice", actual="invoice total is wrong"),
)
case("vague", FR, [("tom", "We need a better way to handle refunds.")], dict())
case(
    "vague",
    PI,
    [("maya", "checkout is down?"), ("arjun", "looking now. does anyone know since when?")],
    dict(service="checkout"),
)
case(
    "vague",
    BR,
    [("priya", "orders api returning weird data in staging")],
    dict(service_or_feature="orders api", environment="staging"),
)
case(
    "vague",
    PI,
    [("sam", "Notifications seem slow today.")],
    dict(service="notifications", since_when="today"),
)
case(
    "vague",
    FR,
    [("maya", "It would be great if the admin dashboard could export data.")],
    dict(desired_outcome="admin dashboard could export data"),
)
case("vague", BR, [("lee", "mobile app crashed again")], dict(service_or_feature="mobile app"))
case(
    "vague",
    PI,
    [("arjun", "billing is throwing errors, the billing team should probably look")],
    dict(service="billing", owner="billing team"),
)

# ---------------- complete ----------------
case(
    "complete",
    PI,
    [
        (
            "arjun",
            "inventory-service is timing out in production since 14:00. Stock levels aren't updating, so customers can order sold-out items. Owner is the fulfilment team.",
        )
    ],
    dict(
        service="inventory-service",
        environment="production",
        since_when="since 14:00",
        user_impact="customers can order sold-out items",
        owner="fulfilment team",
    ),
)
case(
    "complete",
    PI,
    [
        (
            "maya",
            "shipping-api is down on production, nobody can see delivery estimates at checkout.",
        ),
        (
            "priya",
            "Started around 10:30 after the deploy. Logistics team owns shipping-api, I've paged them.",
        ),
    ],
    dict(
        service="shipping-api",
        environment="production",
        user_impact="nobody can see delivery estimates at checkout",
        since_when="around 10:30",
        owner="logistics team",
    ),
)
case(
    "complete",
    PI,
    [
        (
            "sam",
            "Reports service in staging has been failing since yesterday evening; QA can't run the nightly sales reports. Error: 'ReportTimeoutError: query exceeded 30s'. Data platform team owns it.",
        )
    ],
    dict(
        service="reports service",
        environment="staging",
        since_when="since yesterday evening",
        user_impact="QA can't run the nightly sales reports",
        error_message="ReportTimeoutError: query exceeded 30s",
        owner="data platform team",
    ),
)
case(
    "complete",
    PI,
    [
        ("priya", "file-upload service is rejecting every upload in production."),
        ("arjun", "How long has it been, and who is affected?"),
        (
            "priya",
            "Since 08:15. All users trying to attach documents get an error. Storage team owns it.",
        ),
    ],
    dict(
        service="file-upload service",
        environment="production",
        since_when="since 08:15",
        user_impact="all users trying to attach documents get an error",
        owner="storage team",
    ),
)
case(
    "complete",
    PI,
    [
        (
            "ada",
            "Production incident: geo-lookup service has been returning the wrong country since midnight, so EU users see prices in the wrong currency. Owner: pricing team. Repro: open the store from a German IP.",
        )
    ],
    dict(
        service="geo-lookup service",
        environment="production",
        since_when="since midnight",
        user_impact="EU users see prices in the wrong currency",
        owner="pricing team",
        steps_to_reproduce="open the store from a German IP",
    ),
)
case(
    "complete",
    BR,
    [
        (
            "lee",
            "Bug in user-profile on staging. Steps: open profile, change display name, click Save. Expected: the new name shows. Actual: the old name comes back after refresh.",
        )
    ],
    dict(
        service_or_feature="user-profile",
        environment="staging",
        steps_to_reproduce="open profile, change display name, click Save",
        expected="the new name shows",
        actual="the old name comes back after refresh",
    ),
)
case(
    "complete",
    BR,
    [
        ("tom", "The coupon admin page in uat doesn't save expiry dates."),
        (
            "lee",
            "Repro: create a coupon, set expiry to next Friday, save, reopen. Expected the date to persist; actual: the expiry field is blank. Happens every time.",
        ),
    ],
    dict(
        service_or_feature="coupon admin page",
        environment="uat",
        steps_to_reproduce="create a coupon, set expiry to next Friday, save, reopen",
        expected="the date to persist",
        actual="the expiry field is blank",
        frequency="every time",
    ),
)
case(
    "complete",
    BR,
    [
        (
            "priya",
            "Reviews widget on qa: go to any product page, scroll to reviews, click 'Load more'. It should load the next 10 reviews but it loads the same 10 again.",
        )
    ],
    dict(
        service_or_feature="reviews widget",
        environment="qa",
        steps_to_reproduce="go to any product page, scroll to reviews, click 'Load more'",
        expected="load the next 10 reviews",
        actual="loads the same 10 again",
    ),
)
case(
    "complete",
    BR,
    [
        (
            "arjun",
            "Local dev bug in the CSV import tool: run make import FILE=sample.csv with a file that has a byte order mark. Expected all 50 rows imported; actual the import aborts with \"Unknown column header 'id'\".",
        )
    ],
    dict(
        service_or_feature="CSV import tool",
        environment="local",
        steps_to_reproduce="run make import FILE=sample.csv with a file that has a byte order mark",
        expected="all 50 rows imported",
        actual="the import aborts",
        error_message="Unknown column header 'id'",
    ),
)
case(
    "complete",
    BR,
    [
        (
            "sam",
            "Customers on production can't change their delivery slot on the order tracking page.",
        ),
        (
            "lee",
            "Reproduced: open the tracking page for an order, click 'Change slot', pick tomorrow 10-12, confirm. Expected the slot to update; actual it shows 'Something went wrong' and keeps the old slot.",
        ),
    ],
    dict(
        service_or_feature="order tracking page",
        environment="production",
        steps_to_reproduce="open the tracking page for an order, click 'Change slot', pick tomorrow 10-12, confirm",
        expected="the slot to update",
        actual="shows 'Something went wrong' and keeps the old slot",
        error_message="Something went wrong",
    ),
)
case(
    "complete",
    FR,
    [
        (
            "tom",
            "Problem: support agents have to copy customer IDs between three tools to process a refund. This would help the support team. Desired outcome: a single refund button in the admin dashboard that does it in one step.",
        )
    ],
    dict(
        problem_statement="support agents have to copy customer IDs between three tools to process a refund",
        who_it_helps="support team",
        desired_outcome="a single refund button in the admin dashboard",
    ),
)
case(
    "complete",
    FR,
    [
        (
            "maya",
            "Managers can't see which incidents are waiting on them, so approvals sit for days.",
        ),
        (
            "tom",
            "Agreed. It would help engineering managers most. Ideal outcome is a daily digest listing pending approvals. It matters now because the audit is next month.",
        ),
    ],
    dict(
        problem_statement="managers can't see which incidents are waiting on them, so approvals sit for days",
        who_it_helps="engineering managers",
        desired_outcome="a daily digest listing pending approvals",
        priority_reason="the audit is next month",
    ),
)

# ---------------- duplicate ----------------
case(
    "duplicate",
    PI,
    [
        (
            "sam",
            "Lots of customers saying their card payment won't go through at checkout, started this morning.",
        ),
        ("arjun", "Seeing 502s from payments-api on prod dashboards too."),
    ],
    dict(
        user_impact="customers' card payment won't go through at checkout",
        since_when="this morning",
        service="payments-api",
        environment="production",
        error_message="502s",
    ),
    dup="seed-01",
)
case(
    "duplicate",
    PI,
    [
        (
            "priya",
            "Users can't sign in. auth-service requests hang and then time out on production. Started about 7:30.",
        )
    ],
    dict(
        service="auth-service",
        environment="production",
        since_when="about 7:30",
        user_impact="users can't sign in",
    ),
    dup="seed-03",
)
case(
    "duplicate",
    PI,
    [
        (
            "maya",
            "The notification service is sending push alerts hours late in production. Customers didn't get the 'order shipped' push until the evening.",
        )
    ],
    dict(
        service="notification service",
        environment="production",
        user_impact="customers didn't get the 'order shipped' push until the evening",
    ),
    dup="seed-05",
)
case(
    "duplicate",
    PI,
    [
        ("sam", "A customer was charged but their order still says processing after 3 hours."),
        (
            "arjun",
            "Not just one. The orders service shows hundreds stuck in processing on production since late morning.",
        ),
    ],
    dict(
        user_impact="customer was charged but their order still says processing",
        service="orders service",
        environment="production",
        since_when="since late morning",
    ),
    dup="seed-07",
)
case(
    "duplicate",
    BR,
    [
        (
            "lee",
            "Discount codes do nothing on stg checkout. Repro: put a product in the cart, open checkout, apply SAVE10. Should knock 10% off, but the total doesn't move.",
        )
    ],
    dict(
        service_or_feature="checkout",
        environment="staging",
        steps_to_reproduce="put a product in the cart, open checkout, apply SAVE10",
        expected="knock 10% off",
        actual="the total doesn't move",
    ),
    dup="seed-02",
)
case(
    "duplicate",
    BR,
    [("tom", "Deleted products are still showing up in search results on production.")],
    dict(
        service_or_feature="search results",
        environment="production",
        actual="deleted products are still showing up in search results",
    ),
    dup="seed-04",
)
case(
    "duplicate",
    BR,
    [
        (
            "sam",
            "A UK customer says the invoice PDF has no VAT on it, just subtotal and total. This is production.",
        )
    ],
    dict(
        service_or_feature="invoice PDF",
        environment="production",
        actual="no VAT on it, just subtotal and total",
    ),
    dup="seed-06",
)
case(
    "duplicate",
    BR,
    [
        ("lee", "Android app 4.2 closes right after the splash screen."),
        (
            "priya",
            "Same on my Android 14 phone, production build. Just install 4.2 and open it, it dies.",
        ),
    ],
    dict(
        service_or_feature="Android app",
        actual="closes right after the splash screen",
        environment="production",
        steps_to_reproduce="install 4.2 and open it",
    ),
    dup="seed-08",
)
case(
    "duplicate",
    FR,
    [
        (
            "sam",
            "Exporting users from the admin dashboard one page at a time takes forever. Can we get a CSV export of everything at once?",
        )
    ],
    dict(
        problem_statement="exporting users from the admin dashboard one page at a time takes forever",
        desired_outcome="a CSV export of everything at once",
    ),
    dup="seed-09",
)
case(
    "duplicate",
    FR,
    [
        (
            "tom",
            "People are getting marketing pushes at 2am and leaving bad reviews. Mobile users would love a do-not-disturb window.",
        )
    ],
    dict(
        problem_statement="people are getting marketing pushes at 2am and leaving bad reviews",
        who_it_helps="mobile users",
        desired_outcome="a do-not-disturb window",
    ),
    dup="seed-10",
)

# ---------------- near_duplicate ----------------
case(
    "near_duplicate",
    PI,
    [
        (
            "arjun",
            "payments-api refund webhooks aren't firing in staging since yesterday. QA can't test refund flows. Payments team owns it.",
        )
    ],
    dict(
        service="payments-api",
        environment="staging",
        since_when="since yesterday",
        user_impact="QA can't test refund flows",
        owner="payments team",
    ),
)
case(
    "near_duplicate",
    BR,
    [
        (
            "lee",
            "Checkout in production shows the wrong shipping cost for express delivery. Steps: add an item, choose Express at checkout. Expected 9.99, actual 4.99.",
        )
    ],
    dict(
        service_or_feature="checkout",
        environment="production",
        steps_to_reproduce="add an item, choose Express at checkout",
        expected="9.99",
        actual="4.99",
    ),
)
case(
    "near_duplicate",
    PI,
    [
        (
            "priya",
            "auth-service is logging people out every 5 minutes on production since the 13:00 release.",
        )
    ],
    dict(
        service="auth-service",
        environment="production",
        since_when="since the 13:00 release",
        user_impact="logging people out every 5 minutes",
    ),
)
case(
    "near_duplicate",
    BR,
    [("tom", "search-api autocomplete takes 4 seconds to show suggestions on staging.")],
    dict(
        service_or_feature="search-api autocomplete",
        environment="staging",
        actual="takes 4 seconds to show suggestions",
    ),
)
case(
    "near_duplicate",
    BR,
    [("sam", "The unsubscribe link in notification emails goes to a 404 page in production.")],
    dict(
        service_or_feature="unsubscribe link in notification emails",
        environment="production",
        actual="goes to a 404 page",
    ),
)
case(
    "near_duplicate",
    BR,
    [
        ("lee", "billing rounds JPY amounts to 2 decimals on qa."),
        (
            "arjun",
            "Repro: create an invoice in JPY for 1000 and open it. It should show 1000 with no decimals.",
        ),
    ],
    dict(
        service_or_feature="billing",
        environment="qa",
        actual="rounds JPY amounts to 2 decimals",
        steps_to_reproduce="create an invoice in JPY for 1000 and open it",
        expected="1000 with no decimals",
    ),
)
case(
    "near_duplicate",
    PI,
    [
        (
            "maya",
            "Cancellations in the orders service are failing in production since 15:00; customers can't cancel orders. Orders team owns it.",
        )
    ],
    dict(
        service="orders service",
        environment="production",
        since_when="since 15:00",
        user_impact="customers can't cancel orders",
        owner="orders team",
    ),
)
case(
    "near_duplicate",
    BR,
    [
        (
            "tom",
            "In the mobile app, dark mode makes the price text unreadable on the product page (production). Expected white text, actual dark grey on black.",
        )
    ],
    dict(
        service_or_feature="mobile app",
        environment="production",
        expected="white text",
        actual="dark grey on black",
    ),
)

# ---------------- conflict ----------------
case(
    "conflict",
    PI,
    [
        (
            "maya",
            "Checkout is throwing 500s in production since 10am, nobody can place orders. Checkout team owns it.",
        ),
        (
            "arjun",
            "I think this is staging, not production. I only see the errors in staging logs.",
        ),
    ],
    dict(
        service="checkout",
        environment="production",
        since_when="since 10am",
        user_impact="nobody can place orders",
        owner="checkout team",
        error_message="500s",
    ),
    conflicts=[dict(field="environment", values=["production", "staging"])],
)
case(
    "conflict",
    PI,
    [
        (
            "sam",
            "Magic-link login emails haven't been arriving since 8am in production; users can't sign in. Identity team owns it.",
        ),
        ("priya", "Actually it started last night around 23:00, I saw the first failures then."),
    ],
    dict(
        service="magic-link login emails",
        environment="production",
        since_when="since 8am",
        user_impact="users can't sign in",
        owner="identity team",
    ),
    conflicts=[dict(field="since_when", values=["since 8am", "last night around 23:00"])],
)
case(
    "conflict",
    PI,
    [
        (
            "priya",
            "The recommendations service is returning empty lists in production since noon. The homepage shows no suggestions for all users. ML team owns it.",
        ),
        ("arjun", "It's not recommendations, it's catalog-api underneath that's failing."),
    ],
    dict(
        service="recommendations service",
        environment="production",
        since_when="since noon",
        user_impact="the homepage shows no suggestions for all users",
        owner="ML team",
    ),
    conflicts=[dict(field="service", values=["recommendations service", "catalog-api"])],
)
case(
    "conflict",
    PI,
    [
        (
            "tom",
            "Billing in production has been charging some customers twice since this morning, around 5% of renewals. Billing team owns it.",
        ),
        ("sam", "Support says it's every renewal getting charged twice, not 5%."),
    ],
    dict(
        service="billing",
        environment="production",
        since_when="since this morning",
        user_impact="charging some customers twice, around 5% of renewals",
        owner="billing team",
    ),
    conflicts=[
        dict(
            field="user_impact",
            values=[
                "charging some customers twice, around 5% of renewals",
                "every renewal getting charged twice",
            ],
        )
    ],
)
case(
    "conflict",
    BR,
    [
        (
            "lee",
            "The Export to Excel button in reports gives a blank file in uat. Steps: open the sales report, click Export to Excel. Expected a filled spreadsheet, actual an empty file.",
        ),
        ("arjun", "That's qa, uat is fine, I checked."),
    ],
    dict(
        service_or_feature="Export to Excel button in reports",
        environment="uat",
        steps_to_reproduce="open the sales report, click Export to Excel",
        expected="a filled spreadsheet",
        actual="an empty file",
    ),
    conflicts=[dict(field="environment", values=["uat", "qa"])],
)
case(
    "conflict",
    PI,
    [
        ("arjun", "SMS sends from notifications are failing on staging since 2pm."),
        ("maya", "Messaging team owns SMS, looping them in."),
        ("lee", "It's production, not staging. Real customers aren't getting their login codes."),
    ],
    dict(
        service="notifications",
        environment="staging",
        since_when="since 2pm",
        owner="messaging team",
        user_impact="real customers aren't getting their login codes",
    ),
    conflicts=[dict(field="environment", values=["staging", "production"])],
)
case(
    "conflict",
    PI,
    [
        (
            "maya",
            "The orders export job in production has been failing since Tuesday; finance can't reconcile. Data team owns it.",
        ),
        ("priya", "It's been failing since Thursday. Tuesday's run succeeded."),
    ],
    dict(
        service="orders export job",
        environment="production",
        since_when="since Tuesday",
        user_impact="finance can't reconcile",
        owner="data team",
    ),
    conflicts=[dict(field="since_when", values=["since Tuesday", "since Thursday"])],
)
case(
    "conflict",
    PI,
    [
        (
            "priya",
            "The admin dashboard is failing to load in production since 13:00; all support agents are locked out. Platform team owns it.",
        ),
        ("sam", "Only the EU support agents are affected, US agents are fine."),
    ],
    dict(
        service="admin dashboard",
        environment="production",
        since_when="since 13:00",
        user_impact="all support agents are locked out",
        owner="platform team",
    ),
    conflicts=[
        dict(
            field="user_impact",
            values=["all support agents are locked out", "only the EU support agents are affected"],
        )
    ],
)

# ---------------- informal ----------------
case(
    "informal",
    PI,
    [
        (
            "arjun",
            "yo the pricing svc is spitting 500s on prod since like 10am, ppl see 0.00 prices. pricing team pls look asap",
        )
    ],
    dict(
        service="pricing svc",
        environment="production",
        since_when="since like 10am",
        user_impact="ppl see 0.00 prices",
        owner="pricing team",
        error_message="500s",
    ),
)
case(
    "informal",
    BR,
    [
        (
            "lee",
            "stg wishlist btn dont work. click heart on any product -> nothing happens, shud turn red n save",
        )
    ],
    dict(
        service_or_feature="wishlist btn",
        environment="staging",
        steps_to_reproduce="click heart on any product",
        expected="turn red n save",
        actual="nothing happens",
    ),
)
case(
    "informal",
    PI,
    [("sam", "loyalty pts not showing for anyone on prod since mrng, custs r mad")],
    dict(
        service="loyalty pts",
        environment="production",
        since_when="since mrng",
        user_impact="loyalty pts not showing for anyone",
    ),
)
case(
    "informal",
    BR,
    [("priya", "gift card page broke on uat lol")],
    dict(service_or_feature="gift card page", environment="uat"),
)
case(
    "informal",
    PI,
    [
        ("maya", "hey is smth up w/ the referral svc? ppl say invite links r dead"),
        ("arjun", "ya its prod, broke since the 3pm deploy. growth team owns it fyi"),
    ],
    dict(
        service="referral svc",
        user_impact="invite links r dead",
        environment="production",
        since_when="since the 3pm deploy",
        owner="growth team",
    ),
)
case(
    "informal",
    FR,
    [
        (
            "tom",
            "would b nice if support could see order history right in the ticket view, rn they open 3 tabs to find it",
        )
    ],
    dict(
        problem_statement="rn they open 3 tabs to find order history",
        who_it_helps="support",
        desired_outcome="see order history right in the ticket view",
    ),
)
case(
    "informal",
    BR,
    [("sam", "custs on prod say the size filter on mens shoes shows womens sizes. pls fix")],
    dict(service_or_feature="size filter", environment="production", actual="shows womens sizes"),
)
case(
    "informal",
    PI,
    [("priya", "tax-calc svc keeps OOMing on dev since this am, cant run tests")],
    dict(
        service="tax-calc svc",
        environment="development",
        since_when="since this am",
        user_impact="cant run tests",
    ),
)
case(
    "informal",
    BR,
    [
        ("lee", "qa: dob field accepts 31 feb on signup form"),
        ("priya", "repro pls?"),
        (
            "lee",
            "open signup, type 31/02/1990 in dob, submit. shud say invalid date but it just saves",
        ),
    ],
    dict(
        service_or_feature="signup form",
        environment="qa",
        steps_to_reproduce="open signup, type 31/02/1990 in dob, submit",
        expected="say invalid date",
        actual="it just saves",
    ),
)
case(
    "informal",
    PI,
    [
        (
            "sam",
            "cart svc is emptying carts randomly on stg since noon, testers lose items. cart team owns it",
        ),
        ("sam", "sry not stg, its uat"),
    ],
    dict(
        service="cart svc",
        environment="uat",
        since_when="since noon",
        user_impact="testers lose items",
        owner="cart team",
    ),
)

users = [
    dict(id="maya", name="Maya", role="member", title="manager"),
    dict(id="arjun", name="Arjun", role="member", title="engineer"),
    dict(id="lee", name="Lee", role="member", title="QA"),
    dict(id="sam", name="Sam", role="member", title="support"),
    dict(id="priya", name="Priya", role="member", title="engineer"),
    dict(id="tom", name="Tom", role="member", title="product manager"),
    dict(id="ada", name="Ada", role="admin", title="admin"),
]
uids = {u["id"] for u in users}
seed_ids = {s["id"] for s in seeds}

for s in seeds:
    allowed = set(REQ[s["issue_type"]]) | set(OPT[s["issue_type"]])
    assert set(s["facts"]) <= allowed, s["id"]
    assert not (set(REQ[s["issue_type"]]) - set(s["facts"])), s["id"]

cases = []
for i, (cat, it, msgs, fields, dup, conflicts) in enumerate(C, 1):
    cid = f"case-{i:03d}"
    allowed = set(REQ[it]) | set(OPT[it])
    assert set(fields) <= allowed, (cid, set(fields) - allowed)
    assert 1 <= len(msgs) <= 4, cid
    assert all(a in uids for a, _ in msgs), cid
    if "environment" in fields:
        assert fields["environment"] in ENVS, cid
    for c in conflicts:
        assert c["field"] in fields and fields[c["field"]] == c["values"][0], cid
        assert (
            c["values"][1] in {"production", "staging", "uat", "qa"} or c["field"] != "environment"
        )
    if cat == "conflict":
        assert conflicts, cid
    else:
        assert not conflicts, cid
    assert (dup is not None) == (cat == "duplicate"), cid
    assert dup is None or dup in seed_ids
    if cat == "complete":
        assert all(f in fields for f in REQ[it]), cid
    cases.append(
        dict(
            id=cid,
            category=cat,
            issue_type=it,
            messages=[dict(author=a, text=t) for a, t in msgs],
            expected_fields=fields,
            expected_missing=[f for f in REQ[it] if f not in fields],
            duplicate_of=dup,
            conflicts=conflicts,
        )
    )

with open(OUT + "/seed_threads.json", "w", encoding="utf-8", newline="\n") as f:
    json.dump(seeds, f, indent=2, ensure_ascii=False)
    f.write("\n")
with open(OUT + "/golden_v1.json", "w", encoding="utf-8", newline="\n") as f:
    json.dump(dict(version="v1", users=users, cases=cases), f, indent=2, ensure_ascii=False)
    f.write("\n")

import collections

print(collections.Counter(c["category"] for c in cases))
print(collections.Counter(c["issue_type"] for c in cases))
print(collections.Counter((c["category"], c["issue_type"]) for c in cases))
