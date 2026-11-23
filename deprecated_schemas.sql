-- Schemas of tables dropped by Team Pulse migration.
-- First archived: 2026-11-04T08:04:28.832415Z
-- These tables were empty. Kept here for reference only.

-- ===== performance_reviews =====
CREATE TABLE performance_reviews (
	id INTEGER NOT NULL, 
	label VARCHAR(200) NOT NULL, 
	period_start DATE NOT NULL, 
	period_end DATE NOT NULL, 
	window_days INTEGER, 
	note TEXT, 
	created_at DATETIME, 
	PRIMARY KEY (id)
);

-- ===== review_snapshots =====
CREATE TABLE review_snapshots (
	id INTEGER NOT NULL, 
	review_id INTEGER NOT NULL, 
	employee_key VARCHAR(160) NOT NULL, 
	employee_name VARCHAR(160) NOT NULL, 
	tasks_total INTEGER, 
	tasks_done INTEGER, 
	tasks_blocked INTEGER, 
	tasks_overdue INTEGER, 
	story_points INTEGER, 
	commits INTEGER, 
	prs INTEGER, 
	reviews INTEGER, 
	issues_closed INTEGER, 
	messages INTEGER, 
	help_requests INTEGER, 
	blockers_raised INTEGER, 
	after_hours INTEGER, 
	risk_score FLOAT, 
	risk_label VARCHAR(20), 
	perf_score FLOAT, 
	PRIMARY KEY (id), 
	CONSTRAINT uq_review_employee UNIQUE (review_id, employee_key), 
	FOREIGN KEY(review_id) REFERENCES performance_reviews (id) ON DELETE CASCADE
);

