# SPDX-FileCopyrightText: 2026 Kevin Stenzel
#
# SPDX-License-Identifier: GPL-3.0-or-later

"""Every ORM model of the server, imported in one place.

Relationships name their targets as strings ("Server", "Connection.server_id"), and
SQLAlchemy resolves them only when the first query configures the mappers; a model no
import reached by then is unknown, and that query fails. The processes import different
parts of the app, so each imports this module before its first query: the web process
(app/main.py), the scheduler (app/scheduler_main.py), the hook worker
(app/modules/hooks/script_worker.py) and the CLI (app/cli.py).

Base.metadata knows only the tables of the models imported by then, so alembic/env.py
(target_metadata) and tests/conftest.py (create_all) import this module as well.

A new models.py belongs here (tests/test_model_registry.py, tests/test_conftest_models.py).
"""

import app.modules.ansible.models
import app.modules.api_keys.models
import app.modules.audit.models
import app.modules.connections.models
import app.modules.enrollment.models
import app.modules.frp.models
import app.modules.hooks.models
import app.modules.notifications.models
import app.modules.provisioning.models
import app.modules.servers.models
import app.modules.users.models  # noqa: F401
