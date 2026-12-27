# AMPL Compliance

Vercel project root is this directory. The Flask function in api/index.py serves authenticated views. Only public/ contains browser assets. No live records or private configuration belong in Git.

Production requires AMPL_DATABASE (PostgreSQL URI with TLS) and AMPL_GRAPH (private delegated Microsoft connection including the pinned drive, folder and token encryption key). Apply schema.sql to the provisioned compliance database with its existing calendar schema. Bootstrap administrator access using an expiring SHA256 setup digest in hosted_auth, id 1. Never commit the setup code.

Employee verification requires MAIL_TENANT, MAIL_CLIENT and MAIL_SECRET for a Graph sending app authorized for the compliance mailbox. OTP and decision emails use delivery.py. Scheduled reminders and Windows watchdog are separate local services. The ops folder contains Windows reference sources, not Vercel endpoints or a standalone installation. mail/ contains the local email templates.

After deployment check login, role isolation, calendar, folder search and document preview. Use OneDrive for originals and files over 4.2 MB.
