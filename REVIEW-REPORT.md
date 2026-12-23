# MAPSCART review report (20 December 2026)

Everything below was found by reading the code. Django and the internet were not available while reviewing, so
**nothing was run**. Before you publish, run `python manage.py test` once on your computer (see "How to check").

## 1. Fixed in this version

### Payments (most important)
| # | Problem | Fix |
|---|---------|-----|
| 1 | `/api/create-order` let anyone, even signed out, create Razorpay orders of any amount and currency on your account. | Now only a signed-in customer paying for one of their own shop orders can use it. The amount always comes from the shop order. |
| 2 | If the customer paid and then closed the browser, the order stayed "unpaid" and could be auto-cancelled after 48 hours while the money was taken. | New **webhook** `/api/razorpay-webhook/` marks the order paid by itself (needs the setup in section 3). |
| 3 | After a genuine payment, if the server had lost its memory of the order (new server instance, other device), the site answered "success" but marked nothing paid. | The server now asks Razorpay which order the payment belongs to. If it still cannot match, it says so and logs it instead of pretending. |
| 4 | A payment arriving for an already cancelled order was refused with no trace. | It is now written to the log as `PAID BUT CANCELLED` and the customer is told how to get a refund. |

### Security and settings
- Google login can no longer be started by a plain link (`SOCIALACCOUNT_LOGIN_ON_GET = False`). Your Google buttons are forms, so they still work.
- Browsers are told to always use https for the site (HSTS, production only).
- `WHITENOISE_AUTOREFRESH` is now on only while developing. It was slowing every production request.
- Removed the deprecated `STATICFILES_STORAGE` setting.
- The "is this the admin area" check used `'admin' in path`; it now uses `startswith('/admin/')`.
- Reviews: text is now trimmed to the database size (a long review used to crash with an error page), HTML is stripped, the outfit tag is checked against the allowed list, and a wrong email no longer blocks the review.

### Things that did not work or were misleading
- **Home page "Get 10% Off" box threw the email away.** It now saves the address (admin > Contact inquiries, subject "Newsletter signup") and shows a thank-you message. You still need to create a 10% coupon (admin > Coupons) and email it to subscribers.
- **Contact form rejected non-English names** (José, Müller, 李明, محمد, अनिल). Letters of any language are now accepted.
- Product pages said "verified buyer reviews" although anyone can write a review. Wording changed to "customer reviews".
- Removed an unused page function (`home`) that pointed to a template that does not exist.

### Appearance and colours
Low-contrast text colours were darkened so they are readable (WCAG AA, 4.5:1) on the cream and white backgrounds:
grey `#94A3B8` to `#64748B`, green `#059669` to `#047857`, `#16A34A` to `#15803D`, orange `#D97706` to `#B45309`, gold-brown `#9A793F` / `#9C7A3C` to `#7F5F25`. 36 places in 11 templates. Your gold `#C6A66B` is used for borders and buttons with dark text, which is fine, so it is unchanged.

### Tidy-up
- Deleted two one-time helper scripts: `store/check_paytm.py` and `store/remove_jazzmin.py`.
- Removed `django-jazzmin` from `requirements.txt` (it is not used any more; Vercel installs faster).
- The old test that created free-amount Razorpay orders was rewritten for the safer behaviour, and tests were added for the webhook, names in other languages and the newsletter box.

## 2. NOT changed: needs your decision (this blocks "global users")

The shop is built for India only. These need business choices, so I did not guess:
1. **Delivery:** the checkout asks for an Indian state from a fixed list, a 6-digit PIN and a 10-digit Indian mobile. Registration and profile also require a 10-digit number. Overseas customers cannot finish an order. Which countries will you ship to, and at what shipping and customs charge?
2. **Currency:** the USD/GBP/EUR switch only *displays* converted prices. Payment is always charged in INR. Your Razorpay account needs "International payments" switched on, and the checkout should say "charged in INR".
3. **Language and tax:** the whole site is English; no GST/VAT/duty lines are shown.
4. **Privacy for the EU/UK/US:** the privacy page should be reviewed by a lawyer. The checkout page saves name, email and phone of people who abandon checkout (`save_cart_contact`) without asking.

Once you decide 1 and 2, adding a country field and international address rules is a clear, contained job.

## 3. One-time setup for the new webhook
1. Razorpay Dashboard > Settings > Webhooks > **Add new webhook**.
2. URL: `https://mapscart.com/api/razorpay-webhook/` (your real domain).
3. Secret: type a long random text. Tick only **order.paid**. Save.
4. Vercel > Settings > Environment Variables: add `RAZORPAY_WEBHOOK_SECRET` with the **same** text. Redeploy.
Never paste this secret in chat or in GitHub.

## 4. Other findings to plan (not changed)
- **No shared cache:** `settings.py` has no `CACHES`, so each Vercel server instance has its own memory. Login lockouts, the "5 failed logins" counter and cached notifications are then per instance, not global. Fix: a database cache (`CACHES` with `DatabaseCache`, then `python manage.py createcachetable`) or Redis. Needs your database access, so I did not switch it on.
- **Cancelling a paid order does not refund it.** Customers can cancel within 5 hours; stock returns but nobody is refunded automatically. Refund in the Razorpay Dashboard, or add a refund call.
- **Logout is a normal link** (`GET`), so another site could log a customer out. Low risk; change to a small POST form when convenient.
- Reviews are published instantly with no check (`is_approved=True`). Consider approval before display, or a login requirement.
- `.vscode/` is still in the repository (it is in `.gitignore` but was committed earlier). Delete it on GitHub.
- `maps.pdf` in the project root: check it contains nothing private.
- Several templates are very large (`product_detail.html` 5,000 lines, `index.html` 3,200) with the same CSS repeated. Splitting into shared CSS files would cut page weight. This is a refactor, not a bug fix.
- Unused imports remain in `settings.py`, `views.py` (harmless).

## 5. How to check
On your computer, in the project folder:
```
pip install -r requirements.txt
python manage.py test store
python manage.py check
```
All tests should pass. If one fails, send me the red text.

---

# Part 2: new Admin screens (added later the same day)

Built INSIDE your existing admin (same login, same permissions), so nothing else changes for customers.

| Page | Where | What it gives you |
|------|-------|-------------------|
| **Dashboard** | `/admin/` (home) | Received today / 7 days, new orders, paid-waiting-to-ship, awaiting payment, refunds to pay back, stock alerts, latest orders, quick buttons |
| **Inventory** | `/admin/inventory/` | Every product and colour in one table. Filters: Sold out / Running low / Well stocked. Edit the numbers and press **Save stock** |
| **Payments** | `/admin/payments/` | Tabs Paid / Awaiting / Refund needed / Rejected, period filter, search by name, email, phone, order number or Razorpay payment ID, **Mark refunded** button |
| **Theme** | whole admin | Navy and gold colours, readable text, bigger buttons, clear hover and pressed states, light and dark mode |

Safety details:
- Stock is saved as a **change** ("you typed 4, the page showed 2, so add 2"), so a sale that happens while you have the page open is never overwritten.
- Each stock change is written to the admin history (who, what, when).
- Staff see only what their Django permissions allow (view product / view order / change ...). Customers cannot open these pages.
- **Bug fixed:** editing a colour's stock in the old Colours list did not update the product's total. It now does (also on delete).
- **New database columns** on orders: `razorpay_order_id`, `razorpay_payment_id`, `refunded_at` (migration `0057_order_razorpay_ids.py`). The payment ID is stored when a payment succeeds, so you can find and refund it in Razorpay.

## What you must do to publish this part
1. In Neon, make a backup or branch of the database (one click, free).
2. Put the new files on GitHub (the whole project folder from the zip). Vercel redeploys.
3. Run the database update ONCE against the live database. On your computer, in the project folder, with your `.env` containing the Neon `DATABASE_URL`:
   `python manage.py migrate`
   (It only ADDS three empty columns. No data is touched.)
4. Open `https://<your-site>/admin/`, press Ctrl+Shift+R.

Not built yet (say if you want them): a one-click Razorpay **Refund** button (today you refund in the Razorpay Dashboard and press "Mark refunded"), and a CSV/Excel export of orders.
