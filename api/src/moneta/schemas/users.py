"""Answers of the user routes."""

from moneta.schemas.base import Page, View


class UserView(View):
    """A person who can sign in, as others in the household see them."""

    id: str
    display_name: str


class UserPage(Page[UserView]):
    """One page of users."""
