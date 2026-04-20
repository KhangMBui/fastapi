# =============================================================================
# PASS-TO-PASS (P2P) TEST FILE
# =============================================================================
# What is P2P?
#   These tests are expected to PASS both before and after the fix. Their job
#   is to catch regressions — making sure the fix doesn't accidentally break
#   body parameter patterns that already work fine.
#
# What do these tests cover?
#   1. Assignment-style discriminated unions (`pet: Pet = Body(...)`) — the
#      working counterpart to the broken Annotated style.
#   2. Non-discriminated Annotated body (`item: Annotated[Model, Body(...)]`) —
#      the simplest Annotated body form with no union or discriminator.
#   3. Field-name discriminator + Annotated style — uses `Field(discriminator=
#      "field_name")` with `Annotated[Item, Body(...)]`. This combination is
#      unaffected by the bug (the discriminator is stored as an attribute, not
#      as metadata, so there is no duplication) but must continue to work.
#   4. Field-name discriminator (assignment style) — the original working form,
#      adapted from the existing test suite.
#   5. Plain union body (no discriminator, no Annotated) — base-level smoke test.
#
# Test origins:
#   - test_assignment_style_*              → self-written
#   - test_plain_annotated_body            → self-written
#   - test_field_discriminator_annotated   → self-written
#   - test_field_discriminator_style       → adapted from tests/test_union_body_discriminator.py
#   - test_plain_union_post_*              → directly copied from tests/test_union_body.py
# =============================================================================

from typing import Optional, Union

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from pydantic import BaseModel
from typing_extensions import Annotated

from .utils import needs_pydanticv2


# ---------------------------------------------------------------------------
# 1. Assignment-style discriminated union (Pydantic v2)
#    SELF-WRITTEN — no existing test uses callable Discriminator + Tag +
#    assignment-style Body(...) together.
# ---------------------------------------------------------------------------


@pytest.fixture(name="assignment_client")
def assignment_client_fixture() -> TestClient:
    """
    Same Pet discriminated union as the F2P fixture, but registered only with
    the working assignment style (`pet: Pet = Body(...)`). Confirms this style
    continues to work after the fix is applied.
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

    return TestClient(app)


@needs_pydanticv2
def test_assignment_style_cat(assignment_client: TestClient) -> None:
    # Self-written. Assignment-style endpoint correctly resolves Cat payload.
    response = assignment_client.post(
        "/pet/assignment", json={"pet_type": "cat", "meows": 5}
    )
    assert response.status_code == 200, response.text
    assert response.json() == {"pet_type": "cat", "meows": 5}


@needs_pydanticv2
def test_assignment_style_dog(assignment_client: TestClient) -> None:
    # Self-written. Same check for the Dog variant.
    response = assignment_client.post(
        "/pet/assignment", json={"pet_type": "dog", "barks": 3.5}
    )
    assert response.status_code == 200, response.text
    assert response.json() == {"pet_type": "dog", "barks": 3.5}


@needs_pydanticv2
def test_assignment_style_invalid_discriminator(assignment_client: TestClient) -> None:
    # Self-written. Invalid discriminator value must still be rejected with 422.
    response = assignment_client.post("/pet/assignment", json={"pet_type": "fish"})
    assert response.status_code == 422, response.text


# ---------------------------------------------------------------------------
# 2. Non-discriminated Annotated body
#    SELF-WRITTEN — verifies that the simplest Annotated body form
#    (single model, no union, no discriminator) is unaffected by the fix.
# ---------------------------------------------------------------------------


def test_plain_annotated_body() -> None:
    # Uses Annotated[Model, Body(...)] with a plain BaseModel — no union,
    # no discriminator. This is the most basic Annotated body form and must
    # continue to work after the fix.
    from fastapi import Body

    class Item(BaseModel):
        name: str
        price: float

    app = FastAPI()

    @app.post("/item/")
    async def create_item(item: Annotated[Item, Body(...)]):
        return item

    client = TestClient(app)
    response = client.post("/item/", json={"name": "Widget", "price": 9.99})
    assert response.status_code == 200, response.text
    assert response.json() == {"name": "Widget", "price": 9.99}

    # missing required field
    response = client.post("/item/", json={"name": "Widget"})
    assert response.status_code == 422, response.text


# ---------------------------------------------------------------------------
# 3. Field-name discriminator + Annotated style
#    SELF-WRITTEN — uses Field(discriminator="value") (string-based) with
#    Annotated[Item, Body(...)]. The bug only affects callable Discriminator
#    objects stored in metadata; the string discriminator is stored as a
#    FieldInfo attribute and is unaffected. This test confirms that remains
#    true after the fix.
# ---------------------------------------------------------------------------


@needs_pydanticv2
def test_field_discriminator_annotated_style() -> None:
    # Annotated[Item, Body(...)] where Item uses Field(discriminator="value").
    # This exercises the same ModelField code path as the bug but via a
    # different annotation shape — good coverage that adjacent behavior
    # is not accidentally broken.
    from fastapi import Body
    from pydantic import Field, Tag
    from typing_extensions import Literal

    class FirstItem(BaseModel):
        value: Literal["first"]
        price: int

    class OtherItem(BaseModel):
        value: Literal["other"]
        price: float

    Item = Annotated[
        Union[Annotated[FirstItem, Tag("first")], Annotated[OtherItem, Tag("other")]],
        Field(discriminator="value"),
    ]

    app = FastAPI()

    @app.post("/items/annotated")
    def create_item(item: Annotated[Item, Body(...)]) -> dict:
        return {"item": item}

    client = TestClient(app)

    response = client.post("/items/annotated", json={"value": "first", "price": 100})
    assert response.status_code == 200, response.text
    assert response.json() == {"item": {"value": "first", "price": 100}}

    response = client.post("/items/annotated", json={"value": "other", "price": 100.5})
    assert response.status_code == 200, response.text
    assert response.json() == {"item": {"value": "other", "price": 100.5}}

    response = client.post("/items/annotated", json={"value": "unknown", "price": 0})
    assert response.status_code == 422, response.text


# ---------------------------------------------------------------------------
# 4. Field-name discriminator, assignment style
#    ADAPTED FROM tests/test_union_body_discriminator.py::test_discriminator_pydantic_v2
#    The original also asserts the full OpenAPI snapshot; dropped here to avoid
#    snapshot fragility across Pydantic versions. Core assertions preserved.
# ---------------------------------------------------------------------------


@needs_pydanticv2
def test_field_discriminator_style() -> None:
    # Uses Field(discriminator="value") with assignment-style body — the
    # pre-existing working pattern. Exercises the same ModelField path but
    # via a string discriminator (not callable), confirming nothing regressed.
    from pydantic import Field, Tag
    from typing_extensions import Literal

    app = FastAPI()

    class FirstItem(BaseModel):
        value: Literal["first"]
        price: int

    class OtherItem(BaseModel):
        value: Literal["other"]
        price: float

    Item = Annotated[
        Union[Annotated[FirstItem, Tag("first")], Annotated[OtherItem, Tag("other")]],
        Field(discriminator="value"),
    ]

    @app.post("/items/")
    def save_union_body_discriminator(item: Item) -> dict:
        return {"item": item}

    client = TestClient(app)

    response = client.post("/items/", json={"value": "first", "price": 100})
    assert response.status_code == 200, response.text
    assert response.json() == {"item": {"value": "first", "price": 100}}

    response = client.post("/items/", json={"value": "other", "price": 100.5})
    assert response.status_code == 200, response.text
    assert response.json() == {"item": {"value": "other", "price": 100.5}}

    response = client.post("/items/", json={"value": "unknown", "price": 0})
    assert response.status_code == 422, response.text


# ---------------------------------------------------------------------------
# 5. Plain union body (no discriminator, no Annotated)
#    DIRECTLY COPIED from tests/test_union_body.py (test_post_other_item and
#    test_post_item). Models prefixed with underscore to avoid namespace clash.
# ---------------------------------------------------------------------------

_plain_app = FastAPI()


class _Item(BaseModel):
    name: Optional[str] = None


class _OtherItem(BaseModel):
    price: int


@_plain_app.post("/items/")
def save_union_body(item: Union[_OtherItem, _Item]):
    return {"item": item}


_plain_client = TestClient(_plain_app)


def test_plain_union_post_other_item() -> None:
    # Copied from tests/test_union_body.py::test_post_other_item.
    # Plain Union body with no discriminator and no Annotated — basic smoke test.
    response = _plain_client.post("/items/", json={"price": 100})
    assert response.status_code == 200, response.text
    assert response.json() == {"item": {"price": 100}}


def test_plain_union_post_item() -> None:
    # Copied from tests/test_union_body.py::test_post_item.
    response = _plain_client.post("/items/", json={"name": "Foo"})
    assert response.status_code == 200, response.text
    assert response.json() == {"item": {"name": "Foo"}}
