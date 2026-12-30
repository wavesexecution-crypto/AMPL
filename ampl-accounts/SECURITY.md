# Local synthetic use only
Loopback, per-process session key, 30-minute sliding sessions, password hashes, form tokens and server grant checks. The ignored demo-login.txt contains plaintext synthetic credentials. Anyone with filesystem access can read all demo records. No native SQLite row security, login throttling, immutable logs or malware scanner. Upload only trusted fixtures under 5 MB. Activity exposes entity-wide snapshots to granted users. All operational users in an entity share record visibility. Never use confidential files.
## Workspace separation

Each entity key represents a single company, department and vertical. The connection-local grants view requires an application-specific assignment in accounts_access plus workspace module grants. Revoke either to deny access on subsequent requests. Attachments inherit the record scope. Aggregated MIS is limited to explicitly granted workspaces. All local demo profiles are synthetic. Protect the entire private directory from other operating system users. API permissions do not protect against direct filesystem access.

Local verification uses a second user, evidence text and immutable source records. It does not verify the identity of the human operator, validate evidence outside this app, or make the SQLite file tamper-proof. See API.md before any private deployment.
