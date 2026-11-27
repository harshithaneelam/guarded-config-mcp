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
