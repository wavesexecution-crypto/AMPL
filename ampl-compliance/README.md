# AMPL Compliance

Vercel project root is this directory. The Flask function in api/index.py serves authenticated views. Only public/ contains browser assets. No live records or private configuration belong in Git.

Production requires AMPL_DATABASE (PostgreSQL URI with TLS). Document search is turned off online; no OneDrive credential is used. Apply schema.sql to the provisioned compliance database with its existing calendar schema. Bootstrap administrator access using an expiring SHA256 setup digest in hosted_auth, id 1. Never commit the setup code.

Employee sign-in codes stay off until AMPL_MAIL_CLIENT_ID and AMPL_MAIL_CLIENT_SECRET are set, using a separate Microsoft app limited to the compliance mailbox. The administrator can edit tasks online, and edits from several people are merged task by task. Scheduled reminders and Windows watchdog are separate local services. The ops folder contains Windows reference sources, not Vercel endpoints or a standalone installation. mail/ contains the local email templates.

Offline tests: python tests/test_hosted.py and python tests/test_employees.py. After deployment check login, role isolation and calendar.
