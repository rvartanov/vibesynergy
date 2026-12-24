- `vibesynergy db upgrade` and `update` now warn clearly when the database was upgraded but the
  knowledge base was not, and running the upgrade again repairs its search index.
  `vibesynergy kb sync` exits with code 1 when an article or the index failed (#1004).
