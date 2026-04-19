# Discriminated Unions with `Annotated[..., Body(...)]` Raise Unexpected Validation Errors

Link to the issue: https://github.com/fastapi/fastapi/issues/14508

This is fixed in #14512, it is now available in FastAPI 0.124.3 🎉
(So this repo is cloned as 0.124.2)

## Background / Context

FastAPI supports two syntactically equivalent ways to declare a request body parameter:

```python
# Style A: default assignment
pet: Pet = Body(...)

# Style B: Annotated metadata
pet: Annotated[Pet, Body(...)]
```

Both styles are documented, idiomatic, and expected to behave identically. FastAPI also
integrates with Pydantic's discriminated union feature, which allows a request body to accept
one of several model variants, disambiguated by a tagged field:

```python
from typing import Annotated, Union
from pydantic import Discriminator, Tag
from fastapi import Body

class Cat(BaseModel):
    pet_type: str = "cat"
    meows: int

class Dog(BaseModel):
    pet_type: str = "dog"
    barks: float

def get_pet_type(v):
    if isinstance(v, dict):
        return v.get("pet_type", "")
    return getattr(v, "pet_type", "")

Pet = Annotated[
    Union[Annotated[Cat, Tag("cat")], Annotated[Dog, Tag("dog")]],
    Discriminator(get_pet_type),
]
```

This pattern is widely used for polymorphic request bodies in production APIs.

---

## Problem Description

When a discriminated union type (using Pydantic's `Tag` and `Discriminator`) is used as a
request body parameter via the `Annotated[..., Body(...)]` style, FastAPI raises an internal
validation error at request time — even for payloads that are structurally valid.

The same endpoint definition works correctly when `Body(...)` is declared via default
assignment style (`param: Type = Body(...)`), but **fails** when declared via `Annotated`
style (`param: Annotated[Type, Body(...)]`).

### Minimal Reproduction

```python
from typing import Annotated, Union
from fastapi import Body, FastAPI
from pydantic import BaseModel, Discriminator, Tag

app = FastAPI()

class Cat(BaseModel):
    pet_type: str = "cat"
    meows: int

class Dog(BaseModel):
    pet_type: str = "dog"
    barks: float

def get_pet_type(v):
    if isinstance(v, dict):
        return v.get("pet_type", "")
    return getattr(v, "pet_type", "")

Pet = Annotated[
    Union[Annotated[Cat, Tag("cat")], Annotated[Dog, Tag("dog")]],
    Discriminator(get_pet_type),
]

# Style A — works correctly:
@app.post("/pet/assignment")
async def create_pet_assignment(pet: Pet = Body()):
    return pet

# Style B — raises a validation error at runtime:
@app.post("/pet/annotated")
async def create_pet_annotated(pet: Annotated[Pet, Body()]):
    return pet
```

**Request body:**

```json
{ "pet_type": "cat", "meows": 5 }
```

**Expected response (both endpoints):**

```json
{ "pet_type": "cat", "meows": 5 }
```

**Actual behavior on `/pet/annotated`:**
A `422 Unprocessable Entity` or an internal server error is raised. The discriminator or tag
metadata is not correctly resolved when the body declaration uses the `Annotated` wrapper
style.

---

## Motivation

The `Annotated[Type, Body(...)]` syntax is the recommended modern style in FastAPI for
attaching parameter metadata without conflating it with default values. Users who migrate to
this style, or who write new endpoints using it, expect full feature parity with the
`= Body(...)` style.

The breakage specifically affects APIs that:

- Use polymorphic request bodies (common in domain-driven or event-driven systems)
- Rely on Pydantic's `Discriminator` and `Tag` for type routing
- Use the `Annotated` style for cleaner type annotations

This inconsistency causes silent breakage for users upgrading or writing new endpoints in
the recommended style, making it a correctness regression.

---

## Requirements

1. **Equivalent body declaration behavior**: Declaring a request body parameter as `param: T = Body(...)` and as `param: Annotated[T, Body(...)]` must result in equivalent request validation, response behavior, and resolved model type for the same input payload.

2. **Correct discriminated union validation**: When a request body is declared as a discriminated union using Pydantic `Discriminator` and `Tag`, FastAPI must correctly validate valid payloads and resolve them to the appropriate union variant when either body declaration style is used.

3. **Correct handling of invalid payloads**: Payloads that do not match any allowed union variant, or that are missing required fields for the selected variant, must continue to be rejected with a `422 Unprocessable Entity` response.

4. **Support nested annotation usage**: If the request body type is itself defined using `Annotated[...]` and then used again inside `Annotated[..., Body(...)]`, FastAPI must handle the combined annotations without losing or misinterpreting validation-related information.

5. **Support both discriminator forms**: The behavior must be correct for both callable discriminators and field-name-based discriminators.

6. **No regressions for existing parameter patterns**: The change must not break existing request body handling for `= Body(...)`, non-discriminated `Annotated[..., Body(...)]` parameters, or plain union-based body types that do not use discriminators.

7. **Preserve schema correctness**: The generated OpenAPI schema for affected endpoints must continue to describe the request body structure accurately, including the union variants used by discriminated request bodies.

---

## Edge Cases / Constraints

- **Double-`Annotated` wrapping**: When `Pet = Annotated[Union[...], Discriminator(...)]` and
  the endpoint uses `Annotated[Pet, Body(...)]`, this creates a two-level `Annotated` structure.
  Both layers of annotation metadata must be handled consistently such that no information required for validation is lost or misinterpreted.
- **Multiple body parameters**: Endpoints with more than one body parameter declared via
  `Annotated` must each resolve their discriminators independently.
- **Optional discriminated unions**: `Annotated[Optional[Pet], Body(...)]` should also behave
  correctly — `None` is a valid value when the parameter is not required.
- **Async and sync handlers**: Both `async def` and `def` endpoint handlers must behave
  identically.
- **OpenAPI schema generation**: The `/openapi.json` schema must continue to reflect the correct
  union structure; the fix must not corrupt schema generation for affected endpoints.

---

## Interface

### Endpoint Handler Signatures

Both of the following handler signatures must be accepted by FastAPI and behave identically
for the same input payload. The parameter type `Pet` is the discriminated union type defined
below.

```python
from typing import Annotated, Union
from fastapi import Body, FastAPI
from fastapi.testclient import TestClient
from pydantic import BaseModel, Discriminator, Tag

class Cat(BaseModel):
    pet_type: str = "cat"
    meows: int

class Dog(BaseModel):
    pet_type: str = "dog"
    barks: float

def get_pet_type(v):
    if isinstance(v, dict):
        return v.get("pet_type", "")
    return getattr(v, "pet_type", "")

Pet = Annotated[
    Union[Annotated[Cat, Tag("cat")], Annotated[Dog, Tag("dog")]],
    Discriminator(get_pet_type),
]

app = FastAPI()

# Handler 1 — default assignment style (must remain working)
@app.post("/pet/assignment")
async def create_pet_assignment(pet: Pet = Body()) -> dict:
    return pet

# Handler 2 — Annotated style (must be fixed to work)
@app.post("/pet/annotated")
async def create_pet_annotated(pet: Annotated[Pet, Body()]) -> dict:
    return pet
```

- `pet` in both handlers must be the resolved Pydantic model instance (`Cat` or `Dog`),
  not a raw `dict`.
- The return value is serialized automatically by FastAPI's JSON response layer.
- Both `async def` and `def` handler forms must work identically.

### TestClient Request/Response Contract

Tests will use `fastapi.testclient.TestClient` against the app above. The following contracts
must hold:

| Endpoint | Request body | Expected status | Expected response body |
|---|---|---|---|
| `POST /pet/assignment` | `{"pet_type": "cat", "meows": 5}` | `200` | `{"pet_type": "cat", "meows": 5}` |
| `POST /pet/annotated` | `{"pet_type": "cat", "meows": 5}` | `200` | `{"pet_type": "cat", "meows": 5}` |
| `POST /pet/assignment` | `{"pet_type": "dog", "barks": 3.5}` | `200` | `{"pet_type": "dog", "barks": 3.5}` |
| `POST /pet/annotated` | `{"pet_type": "dog", "barks": 3.5}` | `200` | `{"pet_type": "dog", "barks": 3.5}` |
| `POST /pet/annotated` | `{"pet_type": "fish"}` | `422` | validation error detail |

### OpenAPI Schema Contract

A `GET /openapi.json` request must return a schema where:

- Both `/pet/assignment` and `/pet/annotated` have a `requestBody` entry.
- Each `requestBody` schema references the `Cat` and `Dog` component schemas (via `$ref`).
- The `components/schemas` section includes fully defined `Cat` and `Dog` schemas with their
  respective required fields (`meows: integer` and `barks: number`).
- Schema generation must not raise errors or produce an empty/malformed schema for either
  endpoint.
