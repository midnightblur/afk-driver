"""The page Tools: every tool with its shelf and whether it is free. Each signed-in user sees it."""


def tools_page(session, store):
    return [{"name": tool.name, "shelf": tool.shelf, "free": tool.free} for tool in store.tools()]
