# =============================================================================
# FAIL-TO-PASS (F2P) TEST FILE
# =============================================================================
# What is F2P?
#   These tests are expected to FAIL on the base (buggy) codebase and PASS
#   only after the correct fix has been implemented. They are the primary
#   signal that an implementation is correct — if all F2P tests pass, the bug
#   has been properly resolved.
#
# What bug are we testing?
#   FastAPI 0.124.2 has a bug where declaring a request body parameter using
#   the Annotated style — `pet: Annotated[Pet, Body(...)]` — crashes at route
#   registration when `Pet` is a Pydantic v2 discriminated union defined with a
#   callable Discriminator (i.e. `Annotated[Union[...], Discriminator(func)]`).
#   The equivalent assignment style `pet: Pet = Body(...)` works fine.
#
# How tests fail on the buggy base:
#   The shared fixture tries to register both body-style endpoints in one app.
#   Registration crashes inside ModelField.__post_init__ at the Annotated
#   endpoint, raising PydanticUserError before any test body runs. All tests
#   show as ERROR (fixture failure) on the buggy base and PASS after the fix.
#
# Ref: https://github.com/fastapi/fastapi/issues/14508
# All tests are self-written — no existing test in the repo covers this case.
# All tests require Pydantic v2 and are guarded by @needs_pydanticv2.
# =============================================================================

from typing import Union

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from pydantic import BaseModel
from typing_extensions import Annotated

from .utils import needs_pydanticv2


@pytest.fixture(name="client")
def client_fixture() -> TestClient:
    """
    Builds a FastAPI app that registers the same discriminated union type
    under two different body declaration styles:

        /pet/assignment  →  pet: Pet = Body(...)          (currently works)
        /pet/annotated   →  pet: Annotated[Pet, Body(...)] (broken on buggy base)

    On the buggy base, registration crashes at /pet/annotated, so every test
    using this fixture errors before its body runs. After the fix, both routes
    register cleanly and requests can be made to either endpoint.

    Pydantic v2 imports (Discriminator, Tag) are deferred inside the fixture
    so that @needs_pydanticv2 can skip tests on Pydantic v1 environments
    without an ImportError at module load time.
    """
    from fastapi import Body
    from pydantic import Discriminator, Tag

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

    @app.post("/pet/assignment")
    async def create_pet_assignment(pet: Pet = Body(...)):
        return pet

    @app.post("/pet/annotated")
    async def create_pet_annotated(pet: Annotated[Pet, Body(...)]):
        return pet

    return TestClient(app)


# ---------------------------------------------------------------------------
# Core correctness: Annotated-style endpoint accepts valid payloads
# ---------------------------------------------------------------------------


@needs_pydanticv2
def test_annotated_style_cat(client: TestClient) -> None:
    # Happy path: valid Cat payload sent to the Annotated-style endpoint.
    # Discriminator must route to Cat and return the data with HTTP 200.
    response = client.post("/pet/annotated", json={"pet_type": "cat", "meows": 5})
    assert response.status_code == 200, response.text
    assert response.json() == {"pet_type": "cat", "meows": 5}


@needs_pydanticv2
def test_annotated_style_dog(client: TestClient) -> None:
    # Happy path: same check for the Dog variant.
    response = client.post("/pet/annotated", json={"pet_type": "dog", "barks": 3.5})
    assert response.status_code == 200, response.text
    assert response.json() == {"pet_type": "dog", "barks": 3.5}


@needs_pydanticv2
def test_annotated_style_invalid_discriminator(client: TestClient) -> None:
    # Sad path: discriminator value ("fish") matches no Tag.
    # After the fix, validation must still run and reject this with 422 —
    # confirming the endpoint isn't just blindly accepting all input.
    response = client.post("/pet/annotated", json={"pet_type": "fish"})
    assert response.status_code == 422, response.text


@needs_pydanticv2
def test_annotated_style_missing_required_field(client: TestClient) -> None:
    # Sad path: discriminator resolves to Cat but required field `meows` is absent.
    response = client.post("/pet/annotated", json={"pet_type": "cat"})
    assert response.status_code == 422, response.text


# ---------------------------------------------------------------------------
# Equivalence: Annotated style and assignment style must behave identically
# ---------------------------------------------------------------------------


@needs_pydanticv2
def test_equivalence_cat_payload(client: TestClient) -> None:
    # Sends the same Cat payload to both endpoints and asserts they return
    # the same status code and response body. This is the core invariant of
    # the fix: the two declaration styles must be semantically identical.
    payload = {"pet_type": "cat", "meows": 5}
    r_assignment = client.post("/pet/assignment", json=payload)
    r_annotated = client.post("/pet/annotated", json=payload)
    assert r_assignment.status_code == r_annotated.status_code == 200
    assert r_assignment.json() == r_annotated.json() == payload


@needs_pydanticv2
def test_equivalence_dog_payload(client: TestClient) -> None:
    # Same equivalence check for the Dog variant.
    payload = {"pet_type": "dog", "barks": 3.5}
    r_assignment = client.post("/pet/assignment", json=payload)
    r_annotated = client.post("/pet/annotated", json=payload)
    assert r_assignment.status_code == r_annotated.status_code == 200
    assert r_assignment.json() == r_annotated.json() == payload


# ---------------------------------------------------------------------------
# OpenAPI schema: Annotated-style endpoint must produce a correct schema
# ---------------------------------------------------------------------------


@needs_pydanticv2
def test_openapi_schema(client: TestClient) -> None:
    # Verifies that schema generation is also correct after the fix.
    # Checks are intentionally flexible:
    #   - we accept anyOf OR oneOf (Pydantic may emit either depending on version)
    #   - we do not assert exact $ref path structure (could be inline or component)
    #   - we verify Cat/Dog appear in components and have their expected fields
    response = client.get("/openapi.json")
    assert response.status_code == 200, response.text
    schema = response.json()

    # Both endpoints must appear in the schema
    for path in ("/pet/annotated", "/pet/assignment"):
        assert path in schema["paths"], f"{path} missing from schema"
        request_body = schema["paths"][path]["post"]["requestBody"]
        assert request_body["required"] is True, f"{path}: requestBody must be required"
        body_schema = request_body["content"]["application/json"]["schema"]
        union_variants = body_schema.get("anyOf") or body_schema.get("oneOf")
        assert union_variants is not None, f"{path}: body schema must use anyOf or oneOf"
        assert len(union_variants) == 2, f"{path}: expected exactly 2 union variants"

    # Cat and Dog component schemas must be present and well-formed
    components = schema.get("components", {}).get("schemas", {})
    assert "Cat" in components, "Cat schema missing from components"
    assert "Dog" in components, "Dog schema missing from components"
    assert "meows" in components["Cat"].get("properties", {}), "Cat must have meows field"
    assert "barks" in components["Dog"].get("properties", {}), "Dog must have barks field"
