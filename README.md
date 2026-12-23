# CargoHub

CargoHub is a Mongolian-language Django platform for customers, cargo companies, and administrators. It keeps each company's shipment and conversation data scoped to that company, while a customer can use several companies from one account.

## Start locally

1. Install dependencies: `pip install -r requirements.txt`.
2. Set a unique `DJANGO_SECRET_KEY` in `.env` (copy `.env.example` to get started). Never commit `.env`.
3. Run `python manage.py migrate` to prepare the SQLite database.
4. Create the first administrator using `python manage.py createsuperuser`.
5. Start the site using `python manage.py runserver` and open `http://127.0.0.1:8000/`.

The guest landing page is public. After login, the site sends users to a dashboard for their role and shows only relevant navigation. Customers verify their email before login. Without SMTP credentials, local verification emails are printed to the runserver console and the code is shown on the verification page only in development mode. For Gmail inbox delivery, set `EMAIL_HOST=smtp.gmail.com`, `EMAIL_PORT=587`, `EMAIL_USE_TLS=true`, and set `EMAIL_HOST_USER`, `EMAIL_HOST_PASSWORD`, and `DEFAULT_FROM_EMAIL` to your Gmail address and Google App Password in `.env`. Use an App Password, not your normal Google password. The app keeps console delivery until the host, username, and password are all present; then it switches to SMTP. Never commit `.env` or share the App Password in chat.

## Main workflows

### Customer

- Register with email and password, verify the six-digit code, sign in, or request a password reset by email.
- View and edit the account name and phone number, browse approved company profiles, and copy a company's overseas warehouse address.
- Join multiple approved cargo companies.
- See packages from every joined company in one dashboard.
- Select any unpaid shipments for one company, view its bank account and transfer amount, then report the transfer for company confirmation.
- Search by tracking number and see company, shipment details, saved tariff price, current state, and timestamped status history.
- Start a conversation with a joined company, reply, and see notices.

### Cargo company

- Register and verify its account. The company waits for administrator approval before managing cargo.
- View and edit its profile, including its bank name, account holder, and account number for customer transfers.
- Create and edit its own tariffs and set a tariff inactive.
- Register a package using only its own tariff. The recipient is linked automatically by email or phone when a unique CargoHub account matches; unmatched recipients are retained as external orders.
- Update shipment status and location, view its own customer list, and confirm or reject customer bank-transfer requests.
- View date-filtered shipment and payment reports, including shipment totals, payment totals, status counts, and a downloadable CSV.
- See and reply to its own conversations.

### Administrator

- Use the custom admin dashboard to approve or suspend companies, manage accounts and shipments, maintain company tariffs, update payments, and review audit activity.
- A company can only be approved after its owner's email is verified. Super admins can create additional super-admin accounts from the user-management page.

## Data rules

- One customer can connect to multiple companies through `CompanyCustomer`.
- Every package references one company and one of that company's tariffs. Its customer link is optional so external orders can be tracked without a CargoHub account.
- Package price and tariff values are snapshotted at registration, so later tariff edits do not change older shipments.
- A payment batch can only contain unpaid shipments for one company. Customers can pay its total using a Bank3 QR code; the app checks the Bank3 QR status and marks the shipment payments paid after Bank3 reports payment.
- Configure `BANK3_EMAIL`, `BANK3_PASSWORD`, and `BANK3_ACCOUNT_ID` in the server environment or local `.env`. The app hashes the password with SHA-256 for Bank3 login and keeps Bank3 credentials out of the browser and repository.
- CargoHub checks QR status while the customer's payment page is open. Bank3 does not send a callback/webhook, so payment confirmation does not run in the background after the page is closed.
- Status changes append to `CargoStatusHistory`.
- Company views always filter by the logged-in owner's company. Customers only see their own records; administrators can oversee all records.
- Email verification codes are stored hashed, expire after ten minutes, and allow at most five attempts.

## Checks

Run `python manage.py check` for configuration checks. Run `python manage.py test --settings=config.test_settings` for automated tests. The test settings use an in-memory SQLite database and never modify the local application database.

## Shared SQLite database

The root `db.sqlite3` file is intentionally tracked so a Git clone or pull receives the same database snapshot. Do not push real customer, shipment, authentication, or other private data to a public repository. Every contributor works on a local copy after cloning; avoid pushing database updates while other contributors are editing the same database, because SQLite files are binary and Git cannot merge concurrent changes.
