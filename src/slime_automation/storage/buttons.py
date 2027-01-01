"""Buttons on saved Screens, and the flows that use them.

A Button is a template with a key, a source Screen, and a position. Workflow JSON
holds copies of that position, so moving a Button also updates the flows.
"""

import logging
from collections.abc import Collection

import numpy as np
from numpy.typing import NDArray

from slime_automation.engine.flow_builder import (
    ButtonArea,
    box_center,
    move_steps,
    search_area,
    steps_use,
    template_refs,
)
from slime_automation.storage.screens import Screen, ScreenStore
from slime_automation.storage.templates import Template, TemplateError, TemplateStore
from slime_automation.storage.workflows import (
    WorkflowEntry,
    WorkflowStore,
    WorkflowStoreError,
)
from slime_automation.vision.matching import MatchError, find_templates, load_png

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

    def matching_screens(self, image: NDArray[np.uint8]) -> list[Screen]:
        """Saved Screens that this device screenshot shows.

        A Screen matches when its marker is in place, or, if it has no marker, when
        all of its Buttons are.
        """
        size = (image.shape[1], image.shape[0])
        by_screen: dict[str | None, list[Template]] = {}
        for template in self.templates.list():
            by_screen.setdefault(template.screen, []).append(template)

        def visible(button: Template) -> bool:
            try:
                return bool(
                    find_templates(
                        image,
                        {button.key: load_png(button.path)},
                        BUTTON_THRESHOLD,
                        search_area(button.rect, size),
                    )
                )
            except MatchError:
                return False

        result = []
        for screen in self.screens.list():
            buttons = by_screen.get(screen.id, [])
            marker = [b for b in buttons if b.key == screen.marker]
            wanted = marker or buttons
            if screen.resolution == size and wanted and all(map(visible, wanted)):
                result.append(screen)
        return result

    def area(self, button: Template) -> ButtonArea:
        return ButtonArea(
            button.key,
            button.rect,
            frozenset(b.key for b in self.buttons(button.screen)),
        )

    def uses(self, template: Template) -> list[WorkflowEntry]:
        """Saved flows that use a Button or any other template."""
        area = self.area(template) if template.key else None

        def used(steps: list[dict]) -> bool:
            if area is not None:
                return steps_use(steps, area)
            names = {ref.casefold() for ref in template_refs(steps)}
            return template.name.casefold() in names

        return [
            entry
            for entry in self.workflows.list()
            if entry.workflow and used(entry.workflow.model_dump(mode="json")["steps"])
        ]

    def _check(
        self,
        screen_id: str,
        name: str,
        rect: Rect,
        ignore: Collection[str],
        own_id: str | None = None,
    ) -> None:
        for other in self.buttons(screen_id):
            if other.id == own_id or other.key in ignore:
                continue
            if other.name.casefold() == name.strip().casefold():
                raise TemplateError(f"This Screen already has a Button named '{name}'.")
            # A coordinate tap is linked to its Button by the centre point.
            if box_center(*other.rect) == box_center(*rect):
                raise TemplateError(
                    f"This area has the same centre as Button '{other.name}'."
                )

    # `ignore` has the keys of Buttons that an unsaved flow has deleted.

    def create(
        self,
        screen: Screen,
        name: str,
        rect: Rect,
        image: bytes,
        ignore: Collection[str] = (),
    ) -> Template:
        self._check(screen.id, name, rect, ignore)
        return self.templates.create(
            image, name, screen.name, BUTTON_THRESHOLD, screen=screen.id, rect=rect
        )

    def rename(
        self, button: Template, name: str, ignore: Collection[str] = ()
    ) -> Template:
        self._check(button.screen, name, button.rect, ignore, button.id)
        return self.templates.update(button.id, name, button.category, button.threshold)

    def move(
        self,
        button: Template,
        rect: Rect,
        image: bytes,
        ignore: Collection[str] = (),
    ) -> list[WorkflowEntry]:
        """Give the Button a new area and image, and update the flows that use it.

        Flows go first. The stored position stays the old one until they all succeed,
        so repeating the call finds and updates the remaining flows.
        """
        self._check(button.screen, button.name, rect, ignore, button.id)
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
