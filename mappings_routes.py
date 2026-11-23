# ======================================================================
# PROJECT MAPPINGS  (paste into app.py, e.g. right above "ADMIN AUTHENTICATION")
#
# 1) Add ProjectMapping to the existing `from database import (...)` list:
#        from database import (
#            init_db, SessionLocal, EmployeeSnapshot, MeetingSnapshot, ProjectMapping,
#            ...
#        )
# 2) Paste everything below.
# ======================================================================
def _mapping_to_dict(r):
    return {
        "id": r.id,
        "name": r.name,
        "jiraKey": r.jira_key or "",
        "githubRepo": r.github_repo or "",
        "slackChannel": r.slack_channel or "",
        "clickupWorkspace": r.clickup_workspace or "",
        "clickupSpace": r.clickup_space or "",
        "clickupProject": r.clickup_project or "",
    }


@app.route("/api/mappings", methods=["GET"])
def api_list_mappings():
    db = SessionLocal()
    try:
        rows = db.query(ProjectMapping).order_by(ProjectMapping.name).all()
        return jsonify({"mappings": [_mapping_to_dict(r) for r in rows]})
    finally:
        db.close()


@app.route("/api/mappings", methods=["POST"])
def api_save_mapping():
    """Create a mapping, or update it when `id` is sent."""
    data = request.json or {}
    name = (data.get("name") or "").strip()
    if not name:
        return jsonify({"error": "Project name is required."}), 400

    fields = {
        "jira_key": (data.get("jiraKey") or "").strip(),
        "github_repo": (data.get("githubRepo") or "").strip(),
        "slack_channel": (data.get("slackChannel") or "").strip(),
        "clickup_workspace": str(data.get("clickupWorkspace") or "").strip(),
        "clickup_space": str(data.get("clickupSpace") or "").strip(),
        "clickup_project": str(data.get("clickupProject") or "").strip(),
    }
    if not any(fields.values()):
        return jsonify({"error": "Link at least one platform (Jira, GitHub, Slack or ClickUp)."}), 400

    db = SessionLocal()
    try:
        row = None
        if data.get("id"):
            row = db.query(ProjectMapping).filter_by(id=int(data["id"])).one_or_none()
        clash = db.query(ProjectMapping).filter(ProjectMapping.name == name)
        if row is not None:
            clash = clash.filter(ProjectMapping.id != row.id)
        if clash.first():
            return jsonify({"error": f'A mapping named "{name}" already exists.'}), 409
        if row is None:
            row = ProjectMapping(name=name)
            db.add(row)
        row.name = name
        for k, v in fields.items():
            setattr(row, k, v)
        db.commit()
        return jsonify({"mapping": _mapping_to_dict(row)})
    finally:
        db.close()


@app.route("/api/mappings/delete", methods=["POST"])
def api_delete_mapping():
    data = request.json or {}
    try:
        mid = int(data.get("id"))
    except (TypeError, ValueError):
        return jsonify({"error": "Missing mapping id."}), 400
    db = SessionLocal()
    try:
        n = db.query(ProjectMapping).filter_by(id=mid).delete(synchronize_session=False)
        db.commit()
        if not n:
            return jsonify({"error": "Mapping not found."}), 404
        return jsonify({"deleted": mid})
    finally:
        db.close()
