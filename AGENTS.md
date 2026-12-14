# Development guidance

Run commands from the repository root. Follow README.md for setup and checks.
Keep service logic independent of HTTP routes. Change the schema with Alembic and
test upgrades and downgrades against temporary databases. Preserve season isolation,
partial dates and audit history. Use fictional data only during demonstration work.
Never commit databases, credentials or private community material.
