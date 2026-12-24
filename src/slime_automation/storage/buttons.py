"""Buttons on saved Screens, and the flows that use them.

A Button is a template with a key, a source Screen, and a position. Workflow JSON
holds copies of that position, so moving a Button also updates the flows.
"""

import logging

from slime_automation.engine.flow_builder import (
    ButtonArea,
    box_center,
    move_steps,
    steps_use,
)
from slime_automation.storage.screens import Screen, ScreenStore
from slime_automation.storage.templates import Template, TemplateError, TemplateStore
from slime_automation.storage.workflows import (
    WorkflowEntry,
    WorkflowStore,
    WorkflowStoreError,
)

logger = logging.getLogger("slime_automation.buttons")

Rect = tuple[int, int, int, int]
BUTTON_THRESHOLD = 0.8


class ButtonUpdateError(ValueError):
    """Some flows could not be updated, so the Button itself was not changed."""

    def __init__(self, message: str, updated: list[WorkflowEntry]) -> None:
        super().__init__(message)
        self.updated = updated


class ButtonLibrary:
    def __init__(
        self, screens: ScreenStore, templates: TemplateStore, workflows: WorkflowStore
    ) -> None:
        self.screens = screens
        self.templates = templates
        self.workflows = workflows

    def buttons(self, screen_id: str) -> list[Template]:
        return [t for t in self.templates.list() if t.key and t.screen == screen_id]

    def area(self, button: Template) -> ButtonArea:
        return ButtonArea(
            button.key,
            button.rect,
            frozenset(b.key for b in self.buttons(button.screen)),
        )

    def uses(self, button: Template) -> list[WorkflowEntry]:
        area = self.area(button)
        return [
            entry
            for entry in self.workflows.list()
            if entry.workflow
            and steps_use(entry.workflow.model_dump(mode="json")["steps"], area)
        ]

    def _check(
        self, screen_id: str, name: str, rect: Rect, own_id: str | None = None
    ) -> None:
        for other in self.buttons(screen_id):
            if other.id == own_id:
                continue
            if other.name.casefold() == name.strip().casefold():
                raise TemplateError(f"This Screen already has a Button named '{name}'.")
            # A coordinate tap is linked to its Button by the centre point.
            if box_center(*other.rect) == box_center(*rect):
                raise TemplateError(
                    f"This area has the same centre as Button '{other.name}'."
                )

    def create(self, screen: Screen, name: str, rect: Rect, image: bytes) -> Template:
        self._check(screen.id, name, rect)
        return self.templates.create(
            image, name, screen.name, BUTTON_THRESHOLD, screen=screen.id, rect=rect
        )

    def rename(self, button: Template, name: str) -> Template:
        self._check(button.screen, name, button.rect, button.id)
        return self.templates.update(button.id, name, button.category, button.threshold)

    def move(self, button: Template, rect: Rect, image: bytes) -> list[WorkflowEntry]:
        """Give the Button a new area and image, and update the flows that use it.

        Flows go first. The stored position stays the old one until they all succeed,
        so repeating the call finds and updates the remaining flows.
        """
        self._check(button.screen, button.name, rect, button.id)
        size = self.screens.get(button.screen).resolution
        area = self.area(button)
        updated, problems = [], []
        for entry in self.uses(button):
            try:
                expected = entry.path.read_bytes()
                data = self.workflows.read(entry.path).model_dump(mode="json")
                data["steps"] = move_steps(data["steps"], area, rect, size)
                updated.append(self.workflows.update(entry.path, data, expected))
            except (OSError, WorkflowStoreError) as exc:
                problems.append(f"{entry.workflow.id}: {exc}")
        if problems:
            logger.warning("Button %s was not moved: %s", button.key, problems)
            raise ButtonUpdateError(
                "Button not changed, because some flows could not be updated. "
                "Try again. " + "; ".join(problems),
                updated,
            )
        self.templates.replace_image(button.id, image)
        self.templates.update(
            button.id, button.name, button.category, button.threshold, rect=rect
        )
        logger.info("Button %s moved; %d flow(s) updated.", button.key, len(updated))
        return updated

    def _refuse_if_used(self, button: Template) -> None:
        users = [entry.workflow.name for entry in self.uses(button)]
        if users:
            raise TemplateError(
                f"Button '{button.name}' is used by: {', '.join(users)}."
            )

    def delete(self, button: Template) -> None:
        self._refuse_if_used(button)
        if self.screens.get(button.screen).marker == button.key:
            self.screens.update(button.screen, marker="")
        self.templates.delete(button.id)

    def delete_screen(self, screen: Screen) -> None:
        buttons = self.buttons(screen.id)
        for button in buttons:
            self._refuse_if_used(button)
        for button in buttons:
            self.templates.delete(button.id)
        self.screens.delete(screen.id)

    def rename_screen(self, screen: Screen, name: str) -> Screen:
        renamed = self.screens.update(screen.id, name=name)
        for button in self.buttons(screen.id):
            self.templates.update(
                button.id, button.name, renamed.name, button.threshold
            )
        return renamed
