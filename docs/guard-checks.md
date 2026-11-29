# Guard checks

Each guard is broken by a throwaway edit, its test is run and shown failing, and the file is
restored with `git checkout -- <file>` (from the staged copy). The full suite is then rerun green.
Commands were run in Git Bash from the repo root.

## M1 — MOCK API guards

Before the breaks: `git add -A`. After all three restores: `.venv/Scripts/python.exe -m pytest`
→ `24 passed`.

### a) Tenant-mismatch 403 check → test 7 fails

> Recorded before test 7 was split. It is now test_07a (GET) and test_07b (PUT); this run stopped on the first GET, so the PUT path was proven separately in a2 below.

Edit:
```
sed -i 's/        raise HTTPException(status_code=403, detail="tenant mismatch")/        pass  # GUARD-BREAK: 403 check disabled/' src/guarded_config/mock_api/app.py
```
```diff
-        raise HTTPException(status_code=403, detail="tenant mismatch")
+        pass  # GUARD-BREAK: 403 check disabled
```
Test:
```
.venv/Scripts/python.exe -m pytest "tests/test_mock_api.py::test_07_tenant_mismatch_is_403_and_put_changes_nothing"
```
```
============================= test session starts =============================
platform win32 -- Python 3.13.2, pytest-9.2.0, pluggy-1.7.0
rootdir: C:\Users\preet\projects\lever-ai-guarded-mcp
configfile: pyproject.toml
plugins: anyio-4.16.0
collected 1 item

tests\test_mock_api.py F                                                 [100%]

================================== FAILURES ===================================
___________ test_07_tenant_mismatch_is_403_and_put_changes_nothing ____________

client = <starlette.testclient.TestClient object at 0x000001E8FEC68EC0>

    def test_07_tenant_mismatch_is_403_and_put_changes_nothing(client):
>       assert client.get("/tenants/acme/settings", headers=EMPTYCO).status_code == 403
E       AssertionError: assert 200 == 403
E        +  where 200 = <Response [200 OK]>.status_code
E        +    where <Response [200 OK]> = get('/tenants/acme/settings', headers={'X-Mock-Tenant': 'emptyco'})
E        +      where get = <starlette.testclient.TestClient object at 0x000001E8FEC68EC0>.get

tests\test_mock_api.py:74: AssertionError
=========================== short test summary info ===========================
FAILED tests/test_mock_api.py::test_07_tenant_mismatch_is_403_and_put_changes_nothing
============================== 1 failed in 1.10s ==============================
```
Restore: `git checkout -- src/guarded_config/mock_api/app.py` (then `git diff` on the file is empty).

### b) Version compare in PUT → test 9 fails

Edit:
```
sed -i 's/            if body.expected_version != current:/            if False:  # GUARD-BREAK: version compare disabled/' src/guarded_config/mock_api/app.py
```
```diff
-            if body.expected_version != current:
+            if False:  # GUARD-BREAK: version compare disabled
```
Test:
```
.venv/Scripts/python.exe -m pytest "tests/test_mock_api.py::test_09_stale_put_is_409_and_changes_nothing"
```
```
============================= test session starts =============================
platform win32 -- Python 3.13.2, pytest-9.2.0, pluggy-1.7.0
rootdir: C:\Users\preet\projects\lever-ai-guarded-mcp
configfile: pyproject.toml
plugins: anyio-4.16.0
collected 1 item

tests\test_mock_api.py F                                                 [100%]

================================== FAILURES ===================================
________________ test_09_stale_put_is_409_and_changes_nothing _________________

client = <starlette.testclient.TestClient object at 0x000002A9DC198EC0>

    def test_09_stale_put_is_409_and_changes_nothing(client):
        first = client.put(
            "/tenants/acme/settings/leave.annual_days",
            headers=ACME,
            json={"value": 30, "expected_version": 1},
        )
        assert first.status_code == 200
    
        stale = client.put(
            "/tenants/acme/settings/leave.annual_days",
            headers=ACME,
            json={"value": 40, "expected_version": 1},
        )
>       assert stale.status_code == 409
E       assert 200 == 409
E        +  where 200 = <Response [200 OK]>.status_code

tests\test_mock_api.py:120: AssertionError
=========================== short test summary info ===========================
FAILED tests/test_mock_api.py::test_09_stale_put_is_409_and_changes_nothing
============================== 1 failed in 1.30s ==============================
```
Restore: `git checkout -- src/guarded_config/mock_api/app.py` (then `git diff` on the file is empty).

### c) annual_days range check → test 10 (61 case) fails

Edit:
```
sed -i 's/    return is_int(value) and 0 <= value <= 60/    return is_int(value) and 0 <= value  # GUARD-BREAK: upper bound removed/' src/guarded_config/mock_api/app.py
```
```diff
-    return is_int(value) and 0 <= value <= 60
+    return is_int(value) and 0 <= value  # GUARD-BREAK: upper bound removed
```
Test:
```
.venv/Scripts/python.exe -m pytest "tests/test_mock_api.py::test_10_invalid_value_is_422_and_changes_nothing[annual_days-61]"
```
```
============================= test session starts =============================
platform win32 -- Python 3.13.2, pytest-9.2.0, pluggy-1.7.0
rootdir: C:\Users\preet\projects\lever-ai-guarded-mcp
configfile: pyproject.toml
plugins: anyio-4.16.0
collected 1 item

tests\test_mock_api.py F                                                 [100%]

================================== FAILURES ===================================
______ test_10_invalid_value_is_422_and_changes_nothing[annual_days-61] _______

client = <starlette.testclient.TestClient object at 0x00000239CA265010>
key = 'leave.annual_days', bad_value = 61

    @pytest.mark.parametrize("key,bad_value", INVALID_VALUES)
    def test_10_invalid_value_is_422_and_changes_nothing(client, key, bad_value):
        before = get_setting(client, key)
        put = client.put(
            f"/tenants/acme/settings/{key}",
            headers=ACME,
            json={"value": bad_value, "expected_version": 1},
        )
>       assert put.status_code == 422
E       assert 200 == 422
E        +  where 200 = <Response [200 OK]>.status_code

tests\test_mock_api.py:151: AssertionError
=========================== short test summary info ===========================
FAILED tests/test_mock_api.py::test_10_invalid_value_is_422_and_changes_nothing[annual_days-61]
============================== 1 failed in 1.08s ==============================
```
Restore: `git checkout -- src/guarded_config/mock_api/app.py` (then `git diff` on the file is empty).

### a2) Tenant-mismatch on PUT → test_07b fails

Added after test 7 was split into 07a (GET) and 07b (PUT), so the cross-tenant write itself is
shown to be caught. Before the break: `git add -A`. After the restore:
`.venv/Scripts/python.exe -m pytest` → `28 passed`.

Edit:
```
sed -i 's/        raise HTTPException(status_code=403, detail="tenant mismatch")/        pass  # GUARD-BREAK: 403 check disabled/' src/guarded_config/mock_api/app.py
```
```diff
-        raise HTTPException(status_code=403, detail="tenant mismatch")
+        pass  # GUARD-BREAK: 403 check disabled
```
Test:
```
.venv/Scripts/python.exe -m pytest "tests/test_mock_api.py::test_07b_tenant_mismatch_put_is_403_and_changes_nothing"
```
```
============================= test session starts =============================
platform win32 -- Python 3.13.2, pytest-9.2.0, pluggy-1.7.0
rootdir: C:\Users\preet\projects\lever-ai-guarded-mcp
configfile: pyproject.toml
plugins: anyio-4.16.0
collected 1 item

tests\test_mock_api.py F                                                 [100%]

================================== FAILURES ===================================
___________ test_07b_tenant_mismatch_put_is_403_and_changes_nothing ___________

client = <starlette.testclient.TestClient object at 0x0000012CA6DCCEC0>

    def test_07b_tenant_mismatch_put_is_403_and_changes_nothing(client):
        put = client.put(
            "/tenants/acme/settings/leave.annual_days",
            headers=EMPTYCO,
            json={"value": 30, "expected_version": 1},
        )
>       assert put.status_code == 403
E       assert 200 == 403
E        +  where 200 = <Response [200 OK]>.status_code

tests\test_mock_api.py:86: AssertionError
=========================== short test summary info ===========================
FAILED tests/test_mock_api.py::test_07b_tenant_mismatch_put_is_403_and_changes_nothing
============================== 1 failed in 0.73s ==============================
```
Restore: `git checkout -- src/guarded_config/mock_api/app.py` (then `git diff` on the file is empty).

## M2 — MCP read tools

Before the breaks: `git add -A`. Each restore: `git checkout -- src/guarded_config/mcp_server/server.py`
(then `git diff` on the file is empty). After both restores: `.venv/Scripts/python.exe -m pytest`
→ `39 passed`.

### a) Out-of-scope check in get_setting → test 7 fails

Edit:
```
sed -i '/        if key not in MANIFEST:/,+1d' src/guarded_config/mcp_server/server.py
```
```diff
-        if key not in MANIFEST:
-            raise ToolError(f"out of scope: '{key}' is not covered; see capabilities")
```
Test:
```
.venv/Scripts/python.exe -m pytest "tests/test_mcp_read_tools.py::test_07_out_of_scope_key_is_refused_without_calling_mock_api"
```
```
============================= test session starts =============================
platform win32 -- Python 3.13.2, pytest-9.2.0, pluggy-1.7.0
rootdir: C:\Users\preet\projects\lever-ai-guarded-mcp
configfile: pyproject.toml
plugins: anyio-4.16.0
collected 1 item

tests\test_mcp_read_tools.py F                                           [100%]

================================== FAILURES ===================================
________ test_07_out_of_scope_key_is_refused_without_calling_mock_api _________

    async def test_07_out_of_scope_key_is_refused_without_calling_mock_api():
        async with connect() as (client, _, requests):
            result = await client.call_tool("get_setting", {"key": "payroll.bank_account"})
        assert result.is_error is True
>       assert "out of scope" in error_text(result)
E       assert 'out of scope' in "Error executing tool get_setting: 'payroll.bank_account' is not set for this tenant"
E        +  where "Error executing tool get_setting: 'payroll.bank_account' is not set for this tenant" = error_text(CallToolResult(meta={'io.modelcontextprotocol/serverInfo': {'name': 'guarded-config-mcp', 'version': '0.0.1'}}, conten...ot set for this tenant", annotations=None, meta=None)], structured_content=None, is_error=True, result_type='complete'))

tests\test_mcp_read_tools.py:112: AssertionError
=========================== short test summary info ===========================
FAILED tests/test_mcp_read_tools.py::test_07_out_of_scope_key_is_refused_without_calling_mock_api
============================== 1 failed in 1.47s ==============================
```
The out-of-scope key reached the MOCK API (404 → "not set") instead of being refused locally.

### b) Tenant parameter added to get_setting → test 2 fails

Edit:
```
sed -i 's/    async def get_setting(key: str) -> dict\[str, Any\]:/    async def get_setting(key: str, tenant_id: str = "acme") -> dict[str, Any]:/' src/guarded_config/mcp_server/server.py
```
```diff
-    async def get_setting(key: str) -> dict[str, Any]:
+    async def get_setting(key: str, tenant_id: str = "acme") -> dict[str, Any]:
```
Test:
```
.venv/Scripts/python.exe -m pytest "tests/test_mcp_read_tools.py::test_02_no_tool_takes_a_tenant_argument"
```
```
============================= test session starts =============================
platform win32 -- Python 3.13.2, pytest-9.2.0, pluggy-1.7.0
rootdir: C:\Users\preet\projects\lever-ai-guarded-mcp
configfile: pyproject.toml
plugins: anyio-4.16.0
collected 1 item

tests\test_mcp_read_tools.py F                                           [100%]

================================== FAILURES ===================================
___________________ test_02_no_tool_takes_a_tenant_argument ___________________

    async def test_02_no_tool_takes_a_tenant_argument():
        async with connect() as (client, _, _):
            tools = (await client.list_tools()).tools
        for tool in tools:
            properties = tool.input_schema.get("properties", {})
>           assert not [name for name in properties if "tenant" in name.lower()], tool.name
E           AssertionError: get_setting
E           assert not ['tenant_id']

tests\test_mcp_read_tools.py:75: AssertionError
=========================== short test summary info ===========================
FAILED tests/test_mcp_read_tools.py::test_02_no_tool_takes_a_tenant_argument
============================== 1 failed in 1.35s ==============================
```

### c) list_settings filter → test_12 fails

Added in the M2 follow-up, after list_settings was limited to MANIFEST keys. Before the break:
`git add -A`. After the restore: `.venv/Scripts/python.exe -m pytest` → `41 passed`.

Edit:
```
sed -i 's/        settings = \[setting for setting in response.json() if setting\["key"\] in MANIFEST\]/        settings = response.json()  # GUARD-BREAK: MANIFEST filter removed/' src/guarded_config/mcp_server/server.py
```
```diff
-        settings = [setting for setting in response.json() if setting["key"] in MANIFEST]
+        settings = response.json()  # GUARD-BREAK: MANIFEST filter removed
```
Test:
```
.venv/Scripts/python.exe -m pytest "tests/test_mcp_read_tools.py::test_12_list_settings_only_returns_manifest_keys"
```
```
============================= test session starts =============================
platform win32 -- Python 3.13.2, pytest-9.2.0, pluggy-1.7.0
rootdir: C:\Users\preet\projects\lever-ai-guarded-mcp
configfile: pyproject.toml
plugins: anyio-4.16.0
collected 1 item

tests\test_mcp_read_tools.py F                                           [100%]

================================== FAILURES ===================================
______________ test_12_list_settings_only_returns_manifest_keys _______________

    async def test_12_list_settings_only_returns_manifest_keys():
        seed = default_seed()
        seed["acme"]["payroll.bank_account"] = {"value": "XX-1234", "version": 1}
        async with connect(seed=seed) as (client, _, _):
            result = await client.call_tool("list_settings", {})
        assert result.is_error is False
        listed = result.structured_content
>       assert listed["count"] == 3
E       assert 4 == 3

tests\test_mcp_read_tools.py:182: AssertionError
=========================== short test summary info ===========================
FAILED tests/test_mcp_read_tools.py::test_12_list_settings_only_returns_manifest_keys
============================== 1 failed in 1.15s ==============================
```
Restore: `git checkout -- src/guarded_config/mcp_server/server.py` (then `git diff` on the file is empty).
The unfiltered list returned the off-manifest `payroll.bank_account` setting (count 4).

## M2c — entrypoint

Before the break: `git add -A`. Restore: `git checkout -- src/guarded_config/mcp_server/__main__.py`
(then `git diff` on the file is empty). After the restore: `.venv/Scripts/python.exe -m pytest`
→ `44 passed`.

### a) Missing-tenant check replaced by a silent default → tests 1 and 2 fail

Edit:
```
sed -i 's/    tenant_id = os.environ.get("GUARDED_TENANT_ID", "").strip()$/    tenant_id = os.environ.get("GUARDED_TENANT_ID", "").strip() or "acme"  # GUARD-BREAK: silent default/;/    if not tenant_id:/,+2d' src/guarded_config/mcp_server/__main__.py
```
```diff
-    tenant_id = os.environ.get("GUARDED_TENANT_ID", "").strip()
-    if not tenant_id:
-        print("error: GUARDED_TENANT_ID must be set to a non-blank tenant id", file=sys.stderr)
-        return 2
+    tenant_id = os.environ.get("GUARDED_TENANT_ID", "").strip() or "acme"  # GUARD-BREAK: silent default
```
Test:
```
.venv/Scripts/python.exe -m pytest "tests/test_stdio_entrypoint.py::test_01_missing_tenant_exits_2" "tests/test_stdio_entrypoint.py::test_02_blank_tenant_exits_2"
```
```
============================= test session starts =============================
platform win32 -- Python 3.13.2, pytest-9.2.0, pluggy-1.7.0
rootdir: C:\Users\preet\projects\lever-ai-guarded-mcp
configfile: pyproject.toml
plugins: anyio-4.16.0
collected 2 items

tests\test_stdio_entrypoint.py FF                                        [100%]

================================== FAILURES ===================================
_______________________ test_01_missing_tenant_exits_2 ________________________

    def test_01_missing_tenant_exits_2():
        env = dict(os.environ)
        env.pop("GUARDED_TENANT_ID", None)
        result = run_entrypoint(env)
>       assert result.returncode == 2
E       AssertionError: assert 0 == 2
E        +  where 0 = CompletedProcess(args=['C:\Users\preet\projects\lever-ai-guarded-mcp\.venv\Scripts\python.exe', '-m', 'guarded_config.mcp_server'], returncode=0, stdout='', stderr='').returncode

tests\test_stdio_entrypoint.py:52: AssertionError
________________________ test_02_blank_tenant_exits_2 _________________________

    def test_02_blank_tenant_exits_2():
        env = dict(os.environ)
        env["GUARDED_TENANT_ID"] = "   "
        result = run_entrypoint(env)
>       assert result.returncode == 2
E       AssertionError: assert 0 == 2
E        +  where 0 = CompletedProcess(args=['C:\Users\preet\projects\lever-ai-guarded-mcp\.venv\Scripts\python.exe', '-m', 'guarded_config.mcp_server'], returncode=0, stdout='', stderr='').returncode

tests\test_stdio_entrypoint.py:61: AssertionError
=========================== short test summary info ===========================
FAILED tests/test_stdio_entrypoint.py::test_01_missing_tenant_exits_2 - Asser...
FAILED tests/test_stdio_entrypoint.py::test_02_blank_tenant_exits_2 - Asserti...
============================== 2 failed in 3.35s ==============================
```
With the silent default the process started as tenant "acme", served until stdin (DEVNULL) closed,
and exited 0 instead of refusing to start.

## M3 — dry-run proposals

Before the breaks: `git add -A`. Each restore: `git checkout -- <file>` (then `git diff` on the file
is empty). After all three restores: `.venv/Scripts/python.exe -m pytest` → `102 passed`.

### a) A PUT to the MOCK inside propose_change → test 1 fails

Edit:
```
sed -i '/        proposal = store.create_proposal/i\        await http.put(f"/tenants/{tenant_id}/settings/{key}", headers={"X-Mock-Tenant": tenant_id}, json={"value": value, "expected_version": base_version})  # GUARD-BREAK: write in dry run' src/guarded_config/mcp_server/server.py
```
```diff
+        await http.put(f"/tenants/{tenant_id}/settings/{key}", headers={"X-Mock-Tenant": tenant_id}, json={"value": value, "expected_version": base_version})  # GUARD-BREAK: write in dry run
```
Test:
```
.venv/Scripts/python.exe -m pytest "tests/test_mcp_propose.py::test_01_propose_records_pending_and_changes_nothing"
```
```
________________ test_01_propose_records_pending_and_changes_nothing _____________
    ...
        assert proposal["applied"] is False
        assert proposal["mock"] is True
        assert "Nothing was changed" in proposal["next_step"]
    
>       assert after == before
E       AssertionError: assert [{'key': 'app...'version': 1}] == [{'key': 'app...'version': 1}]
E         
E         At index 1 diff: {'key': 'leave.annual_days', 'value': 30, 'version': 2} != {'key': 'leave.annual_days', 'value': 24, 'version': 1}
E         Use -v to get more diff
tests\test_mcp_propose.py:95: AssertionError
=========================== short test summary info ===========================
FAILED tests/test_mcp_propose.py::test_01_propose_records_pending_and_changes_nothing
============================== 1 failed in 1.51s ==============================
```
The tool's own reply still said `applied: false` and "Nothing was changed"; only the MOCK API's own
GET (the system of record) showed the write.

### b) Validator call skipped in propose_change → test 4 fails (all 4 cases)

Edit:
```
sed -i 's/        if not rule\["validate"\](value):/        if False:  # GUARD-BREAK: validator skipped/' src/guarded_config/mcp_server/server.py
```
```diff
-        if not rule["validate"](value):
+        if False:  # GUARD-BREAK: validator skipped
```
Test:
```
.venv/Scripts/python.exe -m pytest "tests/test_mcp_propose.py::test_04_invalid_value_is_refused_without_http_or_rows"
```
```
collected 4 items
tests\test_mcp_propose.py FFFF                                           [100%]
____ test_04_invalid_value_is_refused_without_http_or_rows[annual_days-61] ____
key = 'leave.annual_days', value = 61
    async def test_04_invalid_value_is_refused_without_http_or_rows(db_path, key, value):
        async with connect(db_path) as (client, _, requests):
            result = await propose(client, key, value)
>       assert result.is_error is True
E       AssertionError: assert False is True
E        +  where False = CallToolResult(meta={'io.modelcontextprotocol/serverInfo': {'name': 'guarded-config-mcp', 'version': '0.0.1'}}, conten...g was changed. A human must approve this change_id before it can be applied.'}, is_error=False, result_type='complete').is_error
tests\test_mcp_propose.py:138: AssertionError
(the annual_days-true, annual_days-str and chain-whitespace-name cases fail the same way)
=========================== short test summary info ===========================
FAILED tests/test_mcp_propose.py::test_04_invalid_value_is_refused_without_http_or_rows[annual_days-61]
FAILED tests/test_mcp_propose.py::test_04_invalid_value_is_refused_without_http_or_rows[annual_days-true]
FAILED tests/test_mcp_propose.py::test_04_invalid_value_is_refused_without_http_or_rows[annual_days-str]
FAILED tests/test_mcp_propose.py::test_04_invalid_value_is_refused_without_http_or_rows[chain-whitespace-name]
============================== 4 failed in 2.06s ==============================
```
Without the validator, each invalid value was accepted as a pending proposal.

### c) Tenant filter dropped in store.get_proposal → test 8 fails

Edit:
```
sed -i '/AND tenant = ?/{s/ AND tenant = ?", (change_id, tenant))/", (change_id,))/;s/$/  # GUARD-BREAK: tenant filter dropped/}' src/guarded_config/mcp_server/store.py
```
```diff
-        row = conn.execute("SELECT * FROM proposals WHERE change_id = ? AND tenant = ?", (change_id, tenant)).fetchone()
+        row = conn.execute("SELECT * FROM proposals WHERE change_id = ?", (change_id,)).fetchone()  # GUARD-BREAK: tenant filter dropped
```
Test:
```
.venv/Scripts/python.exe -m pytest "tests/test_mcp_propose.py::test_08_other_tenant_cannot_see_the_proposal"
```
```
________________ test_08_other_tenant_cannot_see_the_proposal _________________
    async def test_08_other_tenant_cannot_see_the_proposal(db_path):
        ...
        async with connect(db_path, "emptyco", mock_app) as (emptyco, _, _):
            other = await emptyco.call_tool("get_proposal", {"change_id": change_id})
            missing = await emptyco.call_tool("get_proposal", {"change_id": missing_id})
    
>       assert other.is_error is True
E       AssertionError: assert False is True
E        +  where False = CallToolResult(meta={'io.modelcontextprotocol/serverInfo': {'name': 'guarded-config-mcp', 'version': '0.0.1'}}, conten...s': 'pending', 'created_at': '2026-11-27T15:32:09.590966+00:00', 'mock': True}, is_error=False, result_type='complete').is_error
tests\test_mcp_propose.py:191: AssertionError
=========================== short test summary info ===========================
FAILED tests/test_mcp_propose.py::test_08_other_tenant_cannot_see_the_proposal
============================== 1 failed in 1.78s ==============================
```
Without the filter, the emptyco server returned acme's proposal.

## M4 — approval guard

Before the breaks: `git add -A`. Each restore: `git checkout -- <file>` (then `git diff` on the file
is empty). After all three restores: `.venv/Scripts/python.exe -m pytest` → `113 passed`.

### a) `AND status = 'approved'` removed from store.claim_for_apply → test 1 fails

A first attempt at this break was discarded: its sed put the comment before the line's trailing
comma, which turned the call into a TypeError, so the test failed for the wrong reason. The run below
is the corrected break.

Edit:
```
sed -i 's/ AND tenant = ? AND status = 'approved'",/ AND tenant = ?",  # GUARD-BREAK: status check removed/' src/guarded_config/mcp_server/store.py
```
```diff
-        "UPDATE proposals SET status = 'applying' WHERE change_id = ? AND tenant = ? AND status = 'approved'",
+        "UPDATE proposals SET status = 'applying' WHERE change_id = ? AND tenant = ?",  # GUARD-BREAK: status check removed
```
Test:
```
.venv/Scripts/python.exe -m pytest "tests/test_approval.py::test_01_unapproved_proposal_is_not_applied"
```
```
_________________ test_01_unapproved_proposal_is_not_applied __________________
    async def test_01_unapproved_proposal_is_not_applied(db_path):
        async with connect(db_path) as (client, mock_app, requests):
            change_id = await propose(client)
            result = await apply(client, change_id)
            setting = await mock_setting(mock_app)
>       assert result.is_error is True
E       AssertionError: assert False is True
E        +  where False = CallToolResult(meta={'io.modelcontextprotocol/serverInfo': {'name': 'guarded-config-mcp', 'version': '0.0.1'}}, conten...ersion': 1}, 'to': {'value': 30}, 'version': 2, 'applied': True, 'mock': True}, is_error=False, result_type='complete').is_error
tests\test_approval.py:133: AssertionError
=========================== short test summary info ===========================
FAILED tests/test_approval.py::test_01_unapproved_proposal_is_not_applied - A...
============================== 1 failed in 1.72s ==============================
```
A pending (never approved) proposal was applied to the MOCK API.

### b) apply_change ignores claim_for_apply's result → test 3 fails; the MOCK's compare-and-set still refuses

Edit:
```
sed -i 's/        if not claimed:/        if False:  # GUARD-BREAK: claim result ignored/' src/guarded_config/mcp_server/server.py
```
```diff
-        if not claimed:
+        if False:  # GUARD-BREAK: claim result ignored
```
Test:
```
.venv/Scripts/python.exe -m pytest "tests/test_approval.py::test_03_applying_twice_is_refused"
```
```
______________________ test_03_applying_twice_is_refused ______________________
        assert first.is_error is False
        assert second.is_error is True
>       assert "already applied" in text(second)
E       assert 'already applied' in "Error executing tool apply_change: stale: 'leave.annual_days' changed since it was proposed (now version 2); nothing was written. Read it again and propose the change again."
tests\test_approval.py:173: AssertionError
=========================== short test summary info ===========================
FAILED tests/test_approval.py::test_03_applying_twice_is_refused - assert 'al...
============================== 1 failed in 2.07s ==============================
```
What the MOCK API answered, from a probe script run with the break in place (a response hook printing
every PUT; propose → approve → apply → apply again):
```
MOCK answered PUT /tenants/acme/settings/leave.annual_days: 200 {"key":"leave.annual_days","value":30,"version":2}
first apply_change -> is_error=False: {..., "status": "applied", ..., "version": 2, "applied": true, "mock": true}
MOCK answered PUT /tenants/acme/settings/leave.annual_days: 409 {"detail":"version_conflict","current_version":2}
second apply_change -> is_error=True: "Error executing tool apply_change: stale: 'leave.annual_days' changed since it was proposed (now version 2); ..."
MOCK now holds: {"key":"leave.annual_days","value":30,"version":2}
```
With the first layer (the claim) disabled, a second PUT was sent, and the second layer — the MOCK's
compare-and-set on `base_version` — refused it with 409. Nothing was written twice. The test still
fails because a second PUT went out at all, and the agent got a misleading "stale" message instead of
"already applied".

### c) Fresh version sent instead of the proposal's base_version → test 8 fails

Edit:
```
sed -i 's/json={"value": proposal\["new_value"\], "expected_version": proposal\["base_version"\]},/json={"value": proposal["new_value"], "expected_version": (await mock_get(f"\/settings\/{key}")).json()["version"]},  # GUARD-BREAK: fresh version/' src/guarded_config/mcp_server/server.py
```
```diff
-                json={"value": proposal["new_value"], "expected_version": proposal["base_version"]},
+                json={"value": proposal["new_value"], "expected_version": (await mock_get(f"/settings/{key}")).json()["version"]},  # GUARD-BREAK: fresh version
```
Test:
```
.venv/Scripts/python.exe -m pytest "tests/test_approval.py::test_08_stale_proposal_fails_and_keeps_the_newer_value"
```
```
___________ test_08_stale_proposal_fails_and_keeps_the_newer_value ____________
    async def test_08_stale_proposal_fails_and_keeps_the_newer_value(db_path, capsys):
        async with connect(db_path) as (client, mock_app, _):
            change_id = await propose(client)  # base version 1
            await mock_put(mock_app, 40, expected_version=1)  # someone else changes it: version 2
            approver(capsys, db_path, "acme", "approve", change_id, "--as", "hr-lead")
            result = await apply(client, change_id)
            setting = await mock_setting(mock_app)
>       assert result.is_error is True
E       AssertionError: assert False is True
E        +  where False = CallToolResult(meta={'io.modelcontextprotocol/serverInfo': {'name': 'guarded-config-mcp', 'version': '0.0.1'}}, conten...ersion': 1}, 'to': {'value': 30}, 'version': 3, 'applied': True, 'mock': True}, is_error=False, result_type='complete').is_error
tests\test_approval.py:243: AssertionError
=========================== short test summary info ===========================
FAILED tests/test_approval.py::test_08_stale_proposal_fails_and_keeps_the_newer_value
============================== 1 failed in 2.03s ==============================
```
The stale proposal (approved against version 1) overwrote someone else's newer change (40, version 2)
and landed as version 3.

## M5 — concurrency

Each break widens a race window on purpose (read, sleep 0.05 s, then write) so the race is lost
reliably. The edits were made with a throwaway patch script (exact text replacement, kept in the
session scratchpad, not in the repo): `.venv/Scripts/python.exe m5_break.py a|b|c`.
Before the breaks: `git add -A`. Each restore: `git checkout -- <file>` (then `git diff` on the file
is empty). After all three restores: `.venv/Scripts/python.exe -m pytest` → `119 passed`.
Flakiness check on the restored code: `tests/test_concurrency.py` 5 runs in a row → 4/4 passed each
run (20/20); slowest test 5.54 s (test_01); each run 13.3–13.7 s.

### a) store.claim_for_apply as read-sleep-write → test 1 fails: 16 winners of 16 threads

```diff
-    return update_one(
-        path,
-        "UPDATE proposals SET status = 'applying' WHERE change_id = ? AND tenant = ? AND status = 'approved'",
-        (change_id, tenant),
-    )
+    import time  # GUARD-BREAK: read-sleep-write, unconditional UPDATE
+    with closing(open_db(path)) as conn, conn:
+        row = conn.execute("SELECT status FROM proposals WHERE change_id = ? AND tenant = ?", (change_id, tenant)).fetchone()
+        time.sleep(0.05)
+        if row is None or row["status"] != "approved":
+            return False
+        conn.execute("UPDATE proposals SET status = 'applying' WHERE change_id = ? AND tenant = ?", (change_id, tenant))
+        return True
```
Test: `.venv/Scripts/python.exe -m pytest "tests/test_concurrency.py::test_01_only_one_thread_claims_an_approved_proposal"`
```
============================= test session starts =============================
platform win32 -- Python 3.13.2, pytest-9.2.0, pluggy-1.7.0
rootdir: C:\Users\preet\projects\lever-ai-guarded-mcp
configfile: pyproject.toml
plugins: anyio-4.16.0
collected 1 item
tests\test_concurrency.py F                                              [100%]
================================== FAILURES ===================================
_____________ test_01_only_one_thread_claims_an_approved_proposal _____________
tests\test_concurrency.py:80: in test_01_only_one_thread_claims_an_approved_proposal
    assert results.count(True) == 1, f"round {round_}: {results.count(True)} winners"
E   AssertionError: round 0: 16 winners
E   assert 16 == 1
E    +  where 16 = <built-in method count of list object at 0x000001B91503A940>(True)
E    +    where <built-in method count of list object at 0x000001B91503A940> = [True, True, True, True, True, True, ...].count
=========================== short test summary info ===========================
FAILED tests/test_concurrency.py::test_01_only_one_thread_claims_an_approved_proposal
============================== 1 failed in 1.35s ==============================
```
Every thread read 'approved' before any of them wrote, so all 16 "claimed" the same proposal.

### b) store.decide as read-sleep-write → test 2 fails: 16 winners of 16 threads

```diff
-    return update_one(
-        path,
-        "UPDATE proposals SET status = ?, decided_by = ?, decided_at = ?, decision_reason = ?"
-        " WHERE change_id = ? AND tenant = ? AND status = 'pending'",
-        (decision, by.strip(), now(), reason, change_id, tenant),
-    )
+    import time  # GUARD-BREAK: read-sleep-write, unconditional UPDATE
+    with closing(open_db(path)) as conn, conn:
+        row = conn.execute("SELECT status FROM proposals WHERE change_id = ? AND tenant = ?", (change_id, tenant)).fetchone()
+        time.sleep(0.05)
+        if row is None or row["status"] != "pending":
+            return False
+        conn.execute(
+            "UPDATE proposals SET status = ?, decided_by = ?, decided_at = ?, decision_reason = ?"
+            " WHERE change_id = ? AND tenant = ?",
+            (decision, by.strip(), now(), reason, change_id, tenant),
+        )
+        return True
```
Test: `.venv/Scripts/python.exe -m pytest "tests/test_concurrency.py::test_02_only_one_decision_wins"`
```
============================= test session starts =============================
platform win32 -- Python 3.13.2, pytest-9.2.0, pluggy-1.7.0
rootdir: C:\Users\preet\projects\lever-ai-guarded-mcp
configfile: pyproject.toml
plugins: anyio-4.16.0
collected 1 item
tests\test_concurrency.py F                                              [100%]
================================== FAILURES ===================================
_______________________ test_02_only_one_decision_wins ________________________
tests\test_concurrency.py:93: in test_02_only_one_decision_wins
    assert len(winners) == 1, f"round {round_}: {len(winners)} winners"
E   AssertionError: round 0: 16 winners
E   assert 16 == 1
E    +  where 16 = len([('approved', 'approver-0'), ('rejected', 'rejecter-0'), ('approved', 'approver-1'), ('rejected', 'rejecter-1'), ('approved', 'approver-2'), ('rejected', 'rejecter-2'), ...])
=========================== short test summary info ===========================
FAILED tests/test_concurrency.py::test_02_only_one_decision_wins - AssertionE...
============================== 1 failed in 1.54s ==============================
```
All 8 approvers and all 8 rejecters were told they won; the stored row shows only the last writer.

### c) MOCK PUT: version check moved outside the lock, sleep before the write → test 3 fails: 16 winners of 16 PUTs

```diff
-        with lock:  # compare-and-set: the version check and the write happen together
-            current = settings[key]["version"] if key in settings else 0
-            if body.expected_version != current:
-                return JSONResponse(
-                    status_code=409,
-                    content={"detail": "version_conflict", "current_version": current},
-                )
+        import time  # GUARD-BREAK: version check moved outside the lock, sleep before the write
+        current = settings[key]["version"] if key in settings else 0
+        if body.expected_version != current:
+            return JSONResponse(
+                status_code=409,
+                content={"detail": "version_conflict", "current_version": current},
+            )
+        time.sleep(0.05)
+        with lock:
```
Test: `.venv/Scripts/python.exe -m pytest "tests/test_concurrency.py::test_03_mock_compare_and_set_lets_one_put_win"`
```
============================= test session starts =============================
platform win32 -- Python 3.13.2, pytest-9.2.0, pluggy-1.7.0
rootdir: C:\Users\preet\projects\lever-ai-guarded-mcp
configfile: pyproject.toml
plugins: anyio-4.16.0
collected 1 item
tests\test_concurrency.py F                                              [100%]
================================== FAILURES ===================================
________________ test_03_mock_compare_and_set_lets_one_put_win ________________
tests\test_concurrency.py:112: in test_03_mock_compare_and_set_lets_one_put_win
    assert statuses.count(200) == 1, f"round {round_}: {statuses.count(200)} winners"
E   AssertionError: round 0: 16 winners
E   assert 16 == 1
E    +  where 16 = <built-in method count of list object at 0x0000023FD6BC8780>(200)
E    +    where <built-in method count of list object at 0x0000023FD6BC8780> = [200, 200, 200, 200, 200, 200, ...].count
=========================== short test summary info ===========================
FAILED tests/test_concurrency.py::test_03_mock_compare_and_set_lets_one_put_win
============================== 1 failed in 1.20s ==============================
```
All 16 PUTs passed the version check on version 1 and all got 200; each wrote version 2, so the
version number alone would not reveal that 15 writes were lost.

## M6 — audit and rollback

The edits were made with a throwaway patch script (exact text replacement, kept in the session
scratchpad, not in the repo): `.venv/Scripts/python.exe m6_break.py a|b|c`.
Before the breaks: `git add -A`. Each restore: `git checkout -- <file>` (then `git diff` on the file
is empty). After all three restores: `.venv/Scripts/python.exe -m pytest` → `132 passed`.

### a) Append-only triggers dropped → test 5 fails

```diff
-CREATE TRIGGER IF NOT EXISTS audit_events_no_update BEFORE UPDATE ON audit_events
-BEGIN
-    SELECT RAISE(ABORT, 'audit_events is append-only');
-END;
-CREATE TRIGGER IF NOT EXISTS audit_events_no_delete BEFORE DELETE ON audit_events
-BEGIN
-    SELECT RAISE(ABORT, 'audit_events is append-only');
-END;
+-- GUARD-BREAK: append-only triggers dropped
```
Test: `.venv/Scripts/python.exe -m pytest "tests/test_audit.py::test_05_audit_events_are_append_only"`
```
____________________ test_05_audit_events_are_append_only _____________________
        conn = sqlite3.connect(db_path)
        try:
>           with pytest.raises(sqlite3.IntegrityError, match="append-only"):
                 ^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^
E           Failed: DID NOT RAISE IntegrityError

tests\test_audit.py:246: Failed
=========================== short test summary info ===========================
FAILED tests/test_audit.py::test_05_audit_events_are_append_only - Failed: DI...
============================== 1 failed in 1.34s ==============================
```
A plain `UPDATE audit_events SET actor = 'someone-else'` went through: the trail could be rewritten.

### b) decide's audit event written on a separate connection after the state change commits → test 6 fails

```diff
-    return update_one(
+    # GUARD-BREAK: state change commits first; the event goes on a separate connection afterwards
+    changed = update_one(
         path,
         "UPDATE proposals SET status = ?, decided_by = ?, decided_at = ?, decision_reason = ?"
         " WHERE change_id = ? AND tenant = ? AND status = 'pending'",
         (decision, name, at, reason, change_id, tenant),
-        {"at": at, "tenant": tenant, "change_id": change_id, "event": decision, "actor": name,
-         "details": {"reason": reason}},
+        None,
     )
+    if changed:
+        record_event(path, tenant, change_id, decision, name, {"reason": reason})
+    return changed
```
Test: `.venv/Scripts/python.exe -m pytest "tests/test_audit.py::test_06_decide_and_its_audit_event_are_one_transaction"`
```
        monkeypatch.setattr(store, "insert_event", insert_bad_event)
        with pytest.raises(sqlite3.IntegrityError):
            store.decide(db_path, "acme", change_id, "approved", "hr-lead")

        row = db_row(db_path, change_id)
>       assert row["status"] == "pending"
E       AssertionError: assert 'approved' == 'pending'
E
E         - pending
E         + approved

tests\test_audit.py:272: AssertionError
=========================== short test summary info ===========================
FAILED tests/test_audit.py::test_06_decide_and_its_audit_event_are_one_transaction
============================== 1 failed in 1.15s ==============================
```
The audit insert failed and decide raised, but the approval had already committed: an approved
proposal with no 'approved' event in the trail.

### c) Rollback based on a fresh GET of the current version instead of applied_version → test 10 fails

```diff
-        key, base_version = original["key"], original["applied_version"]
+        key = original["key"]  # GUARD-BREAK: base_version from a fresh GET, not applied_version
+        base_version = (await mock_get(f"/settings/{key}")).json()["version"]
```
Test: `.venv/Scripts/python.exe -m pytest "tests/test_audit.py::test_10_rollback_after_someone_else_edited_fails_stale"`
```
    async def test_10_rollback_after_someone_else_edited_fails_stale(db_path, capsys):
        async with connect(db_path) as (client, mock_app, _):
            original = await applied_change(client, capsys, db_path)  # 24 -> 30, version 2
            await mock_put(mock_app, 35, expected_version=2)  # someone else: version 3
            result = await rollback(client, original)
            assert result.is_error is False, text(result)
            rollback_id = result.structured_content["change_id"]
            approver(capsys, db_path, "acme", "approve", rollback_id, "--as", "hr-lead")
            applied = await apply(client, rollback_id)
            setting = await mock_setting(mock_app)
>       assert applied.is_error is True
E       AssertionError: assert False is True
E        +  where False = CallToolResult(meta={'io.modelcontextprotocol/serverInfo': {'name': 'guarded-config-mcp', 'version': '0.0.1'}}, conten...ersion': 3}, 'to': {'value': 24}, 'version': 4, 'applied': True, 'mock': True}, is_error=False, result_type='complete').is_error

tests\test_audit.py:369: AssertionError
=========================== short test summary info ===========================
FAILED tests/test_audit.py::test_10_rollback_after_someone_else_edited_fails_stale
============================== 1 failed in 1.44s ==============================
```
The same break rerun with `--showlocals` printed the MOCK's own GET:
`setting = {'key': 'leave.annual_days', 'value': 24, 'version': 4}`. The rollback silently
overwrote the other person's 35 (version 3) with 24; the proposal's "from" still claimed 30.

## M7 — cost tracking

Same method as M6: a throwaway patch script (exact text replacement, kept in the session
scratchpad, not in the repo): `.venv/Scripts/python.exe m7_break.py a|b|c|d|e`.
Before the breaks: `git add -A`. Each restore: `git checkout -- <file>` (then `git diff` on the file
is empty). After all five restores: `.venv/Scripts/python.exe -m pytest` → `143 passed`.
Breaks a–c are the cost-tracking guards; d and e are the two M6 follow-ups.

### a) No tool_calls row when the tool raises ToolError → test 1 fails

```diff
             elif result.get("isError"):
-                ok, response = False, " ".join(block.get("text", "") for block in result.get("content", []))
+                return  # GUARD-BREAK: no tool_calls row when the tool raised ToolError
```
Test: `.venv/Scripts/python.exe -m pytest "tests/test_costs.py::test_01_one_row_per_call_in_order_with_ok_flags"`
```
        rows = call_rows(db_path)
>       assert [row["tool"] for row in rows] == [
            "list_settings",
            "get_setting",
            "get_setting",
            "propose_change",
            "get_proposal",
            "apply_change",
        ]
E       AssertionError: assert ['list_settin...get_proposal'] == ['list_settin...apply_change']
E
E         At index 2 diff: 'propose_change' != 'get_setting'
E         Right contains 2 more items, first extra item: 'get_proposal'
E         Use -v to get more diff

tests\test_costs.py:189: AssertionError
=========================== short test summary info ===========================
FAILED tests/test_costs.py::test_01_one_row_per_call_in_order_with_ok_flags
============================== 1 failed in 1.31s ==============================
```
The out-of-scope get_setting and the refused apply_change left no row. Refusals would vanish from
cost_report, and its error counts would always be 0.

### b) One global HTTP counter that is never reset → test 2 fails

```diff
+GLOBAL_HTTP_CALLS = [0]  # GUARD-BREAK: one global HTTP counter, never reset
 ...
     async def count_http_request(request: httpx.Request) -> None:
-        counter = http_calls.get()
+        counter = GLOBAL_HTTP_CALLS  # GUARD-BREAK
         if counter is not None:
 ...
-        at, started, counter = store.now(), time.perf_counter(), [0]
+        at, started, counter = store.now(), time.perf_counter(), GLOBAL_HTTP_CALLS  # GUARD-BREAK
```
Test: `.venv/Scripts/python.exe -m pytest "tests/test_costs.py::test_02_mock_http_calls_counted_per_call"`
```
      | Traceback (most recent call last):
      |   File "C:\Users\preet\projects\lever-ai-guarded-mcp\tests\test_costs.py", line 215, in test_02_mock_http_calls_counted_per_call
      |     assert [row["mock_http_calls"] for row in call_rows(db_path)] == [1, 1, 0, 1, 0, 0]
      | AssertionError: assert [1, 2, 2, 3, 3, 3] == [1, 1, 0, 1, 0, 0]
      |
      |   At index 1 diff: 2 != 1
      |   Use -v to get more diff
      +------------------------------------
=========================== short test summary info ===========================
FAILED tests/test_costs.py::test_02_mock_http_calls_counted_per_call - Assert...
============================== 1 failed in 1.17s ==============================
```
The assertion runs inside `async with Client(...)`, so pytest shows it wrapped in the SDK's
ExceptionGroup; the outer frames are trimmed here. Each row got the running total, not its own
count: calls that made no HTTP request (out-of-scope get, get_proposal, refused apply) were charged 2 or 3.

### c) The tool_calls insert error propagates → test 5 fails

```diff
         except Exception as error:
-            print(f"telemetry: tool_calls row for {tool!r} not written: {error!r}", file=sys.stderr)
+            raise  # GUARD-BREAK: the telemetry insert error propagates to the caller
```
Test: `.venv/Scripts/python.exe -m pytest "tests/test_costs.py::test_05_telemetry_fails_open"`
```
      | Traceback (most recent call last):
      |   File "C:\Users\preet\projects\lever-ai-guarded-mcp\tests\test_costs.py", line 272, in broken_insert
      |     raise sqlite3.OperationalError("simulated: tool_calls insert failed")
      | sqlite3.OperationalError: simulated: tool_calls insert failed
      |
      | The above exception was the direct cause of the following exception:
      |
      | Traceback (most recent call last):
      |   File "C:\Users\preet\projects\lever-ai-guarded-mcp\tests\test_costs.py", line 276, in test_05_telemetry_fails_open
      |     got = await client.call_tool("get_setting", {"key": KEY})
      ...
      |   File "C:\Users\preet\projects\lever-ai-guarded-mcp\.venv\Lib\site-packages\mcp\shared\direct_dispatcher.py", line 282, in _dispatch_request
      |     raise MCPError(code=INTERNAL_ERROR, message=str(e)) from e
      | mcp.shared.exceptions.MCPError: simulated: tool_calls insert failed
      +------------------------------------
=========================== short test summary info ===========================
FAILED tests/test_costs.py::test_05_telemetry_fails_open - MCPError(-32603, '...
============================== 1 failed in 1.07s ==============================
```
The get_setting itself succeeded (its MOCK GET was made), but the caller got a JSON-RPC internal
error instead of the setting. For propose_change, the proposal would already be stored while the
agent saw a failure, which invites a duplicate proposal.

### d) Follow-up b: user_version check removed → both wrong-layout tests fail

```diff
-        if has_tables and version != SCHEMA_VERSION:
+        if False:  # GUARD-BREAK: user_version check removed
```
Test: `.venv/Scripts/python.exe -m pytest "tests/test_schema_version.py::test_02_old_layout_makes_build_server_raise_and_leaves_the_file_alone" "tests/test_schema_version.py::test_03_entrypoint_exits_2_on_old_layout"`
```
    def test_02_old_layout_makes_build_server_raise_and_leaves_the_file_alone(old_db):
        http = httpx.AsyncClient(base_url="http://mock-api")  # never used: build_server stops first
>       with pytest.raises(store.SchemaMismatch) as raised:
             ^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^
E       Failed: DID NOT RAISE SchemaMismatch

tests\test_schema_version.py:66: Failed
...
>       assert result.returncode == 2
E       AssertionError: assert 0 == 2
E        +  where 0 = CompletedProcess(args=['C:\\Users\\preet\\projects\\lever-ai-guarded-mcp\\.venv\\Scripts\\python.exe', '-m', 'guarded_config.mcp_server'], returncode=0, stdout='', stderr='').returncode

tests\test_schema_version.py:88: AssertionError
=========================== short test summary info ===========================
FAILED tests/test_schema_version.py::test_02_old_layout_makes_build_server_raise_and_leaves_the_file_alone
FAILED tests/test_schema_version.py::test_03_entrypoint_exits_2_on_old_layout
============================== 2 failed in 2.56s ==============================
```
The server started on the M5 file without a word. That file's proposals table has no rollback_of
column, so the first propose_change would have failed at the INSERT instead of at startup.

### e) Follow-up a: apply_started written on a separate connection after the claim commits → test 14 fails

```diff
-    return update_one(
+    # GUARD-BREAK: the claim commits first; apply_started goes on a separate connection afterwards
+    claimed = update_one(
         path,
         "UPDATE proposals SET status = 'applying' WHERE change_id = ? AND tenant = ? AND status = 'approved'",
         (change_id, tenant),
-        {"at": now(), "tenant": tenant, "change_id": change_id, "event": "apply_started", "actor": AGENT,
-         "details": {}},
+        None,
     )
+    if claimed:
+        record_event(path, tenant, change_id, "apply_started", AGENT, {})
+    return claimed
```
Test: `.venv/Scripts/python.exe -m pytest "tests/test_audit.py::test_01_lifecycle_events_in_order_and_match_the_proposal" "tests/test_audit.py::test_13_claim_records_apply_started_and_a_crash_after_it_leaves_applying" "tests/test_audit.py::test_14_claim_and_its_apply_started_event_are_one_transaction"`
```
tests\test_audit.py ..F                                                  [100%]
...
        monkeypatch.setattr(store, "insert_event", insert_bad_event)
        with pytest.raises(sqlite3.IntegrityError):
            store.claim_for_apply(db_path, "acme", change_id)

>       assert db_row(db_path, change_id)["status"] == "approved"  # the claim did not happen
        ^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^
E       AssertionError: assert 'applying' == 'approved'
E
E         - approved
E         + applying

tests\test_audit.py:459: AssertionError
=========================== short test summary info ===========================
FAILED tests/test_audit.py::test_14_claim_and_its_apply_started_event_are_one_transaction
========================= 1 failed, 2 passed in 1.40s =========================
```
What changes: when nothing fails, nothing visible changes. Tests 1 and 13 still pass because the event
is still written, just a moment later, which is why test 14 was added. When the event insert fails,
the claim has already committed: the proposal sits in 'applying' with no apply_started in the trail,
and apply_change gets an exception before its PUT.

### f) Follow-up c: check_layout call removed from the approver CLI → test 1 fails (all 12 cases)

Same script, new entry: `.venv/Scripts/python.exe m7_break.py f`; restore with
`git checkout -- src/guarded_config/approver/__main__.py`, then `.venv/Scripts/python.exe -m pytest` → `158 passed`.

```diff
     if args.command in ("approve", "reject") and not args.name.strip():
         parser.error("--as must be a non-blank name")
-    try:
-        store.check_layout(args.db)
-    except store.SchemaMismatch as error:
-        print(f"error: {error}", file=sys.stderr)
-        return 2
+    # GUARD-BREAK: check_layout call removed
```
Test: `.venv/Scripts/python.exe -m pytest "tests/test_cli_costs.py::test_01_cli_refuses_an_old_layout_and_leaves_the_file_alone" -q --tb=line`
```
E   assert 0 == 2
C:\Users\preet\projects\lever-ai-guarded-mcp\tests\test_cli_costs.py:105: assert 0 == 2
...
E   sqlite3.OperationalError: no such table: audit_events
C:\Users\preet\projects\lever-ai-guarded-mcp\src\guarded_config\mcp_server\store.py:135: sqlite3.OperationalError: no such table: audit_events
...
E   sqlite3.OperationalError: no such table: tool_calls
C:\Users\preet\projects\lever-ai-guarded-mcp\src\guarded_config\mcp_server\store.py:331: sqlite3.OperationalError: no such table: tool_calls
=========================== short test summary info ===========================
FAILED tests/test_cli_costs.py::test_01_cli_refuses_an_old_layout_and_leaves_the_file_alone[list-m5_layout]
FAILED tests/test_cli_costs.py::test_01_cli_refuses_an_old_layout_and_leaves_the_file_alone[list-m6_layout]
FAILED tests/test_cli_costs.py::test_01_cli_refuses_an_old_layout_and_leaves_the_file_alone[show-m5_layout]
FAILED tests/test_cli_costs.py::test_01_cli_refuses_an_old_layout_and_leaves_the_file_alone[show-m6_layout]
FAILED tests/test_cli_costs.py::test_01_cli_refuses_an_old_layout_and_leaves_the_file_alone[approve-m5_layout]
FAILED tests/test_cli_costs.py::test_01_cli_refuses_an_old_layout_and_leaves_the_file_alone[approve-m6_layout]
FAILED tests/test_cli_costs.py::test_01_cli_refuses_an_old_layout_and_leaves_the_file_alone[reject-m5_layout]
FAILED tests/test_cli_costs.py::test_01_cli_refuses_an_old_layout_and_leaves_the_file_alone[reject-m6_layout]
FAILED tests/test_cli_costs.py::test_01_cli_refuses_an_old_layout_and_leaves_the_file_alone[audit-m5_layout]
FAILED tests/test_cli_costs.py::test_01_cli_refuses_an_old_layout_and_leaves_the_file_alone[audit-m6_layout]
FAILED tests/test_cli_costs.py::test_01_cli_refuses_an_old_layout_and_leaves_the_file_alone[costs-m5_layout]
FAILED tests/test_cli_costs.py::test_01_cli_refuses_an_old_layout_and_leaves_the_file_alone[costs-m6_layout]
12 failed in 1.08s
```
Two kinds of failure. Where the old file has the tables a command touches, the command runs and
exits 0: list and show read it, and approve and reject on the M6 file write to it. Run by hand with
the break in place, `approve c1 --as hr-lead` on the M6 fixture exited 0 and left the file at
user_version 0 with c1 `approved` by hr-lead and an `approved` row in its audit_events. Where a table
is missing (audit_events on M5, tool_calls on both), the CLI crashes with a traceback instead of the
one-line exit 2.
