CREATE TABLE IF NOT EXISTS projects(id TEXT PRIMARY KEY, name TEXT NOT NULL, aliases TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS sources(id TEXT PRIMARY KEY, project_id TEXT NOT NULL REFERENCES projects(id), kind TEXT NOT NULL, uri TEXT NOT NULL, current_revision TEXT NOT NULL, updated_at TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS source_versions(source_id TEXT NOT NULL REFERENCES sources(id), revision TEXT NOT NULL, doc TEXT NOT NULL, PRIMARY KEY(source_id,revision));
CREATE TABLE IF NOT EXISTS snapshots(id INTEGER PRIMARY KEY AUTOINCREMENT, project_id TEXT NOT NULL REFERENCES projects(id), author TEXT NOT NULL, data TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS candidates(id TEXT NOT NULL, revision TEXT NOT NULL, project_id TEXT NOT NULL REFERENCES projects(id), draft TEXT NOT NULL, state TEXT NOT NULL CHECK(state IN ('pending','approved','rejected')), created_at TEXT NOT NULL, current INTEGER NOT NULL DEFAULT 1, superseded INTEGER NOT NULL DEFAULT 0, PRIMARY KEY(id,revision));
CREATE UNIQUE INDEX IF NOT EXISTS one_current_candidate ON candidates(id) WHERE current=1;
CREATE TABLE IF NOT EXISTS audit(id INTEGER PRIMARY KEY AUTOINCREMENT, candidate_id TEXT NOT NULL, revision TEXT NOT NULL, action TEXT NOT NULL, actor TEXT NOT NULL, at TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS candidate_bases(id TEXT NOT NULL, revision TEXT NOT NULL, base_revision TEXT NOT NULL, PRIMARY KEY(id,revision));
