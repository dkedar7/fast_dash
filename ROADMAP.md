# Objectives and roadmap

## What Fast Dash is for

Turning a Python function you already have into a web app that people and AI
agents can both use, without writing any frontend code. The function stays a
plain function: you can still import it, test it and call it.

A key goal from here is to be a quick, dynamic app interface for AI agents as
well as for people: function type hints generate the inputs, outputs and layout,
and refresh them when a person or an agent asks for something different.

## Who it serves

- **Someone with a working Python function to share:** a data scientist, analyst,
  engineer or researcher who wants colleagues to use it from a browser.
- **Someone who wants an AI agent to use the same app.** With `mcp_server=True`
  the agent and the person work on the same page, with the same checks.
- **Someone whose AI agent needs a screen for the task at hand.** They offer a few
  typed functions; the agent shows the right one, with only the inputs and the
  layout the task needs, and changes it as the conversation moves on.

What we aim for: a first app from the README runs in ten minutes, type hints
give sensible inputs and outputs with no setup, and when something goes wrong
the message says what to fix.

## What it won't do

- **Replace Dash, Streamlit or a frontend framework.** For many pages, custom
  interactions or a pixel-perfect design, use Dash directly.
- **Host your apps.** It makes a normal web server; the docs show how to deploy it.
- **Tie you to an LLM provider.** Chat works with any function, and provider
  packages stay optional.
- **Run code an agent sends to build a screen.** An agent describes a screen with
  type hints, and only functions you offer can run. Running code a client sends is
  a separate question, and would be a separate feature you turn on.
- **Provide user accounts or permissions.** Put those in front of the app.
- **Break working apps lightly.** A documented example keeps working; what has to
  go is deprecated first.

## What comes next

What we plan to work on next, ordered by how much each item should help someone
new choose Fast Dash and succeed with it. Bugs come first and aren't listed.
Comments and pull requests are welcome; please comment on the issue before
starting, so two people don't do the same work.

1. **Say who Fast Dash is for on the README's first screen.** Lead with "one
   function, usable by people and by AI agents", and say when Streamlit or
   Gradio is the better choice.
2. **A Stop button for long runs.** A `yield`ing function should stop when
   someone presses Stop or closes the tab, as it already does for an agent (#507).
   Merged for single-function apps (#528); tabs, steps and `DynamicDash` are left.
3. **Screens an agent builds from type hints.** First version:
   `DynamicDash(functions=[...])` and the `set_screen` tool. Next: inputs that
   depend on each other (`depends_on`), several functions on one screen, and a
   way for a person to switch functions without an agent.
4. **Show the app inside an AI chat.** An agent can drive an app over MCP, but
   the person has to open a browser to see it. The MCP Apps extension lets a
   tool show a page in the chat, and Claude, ChatGPT, VS Code and Goose support
   it. First step: show the running app after an agent's `invoke`, and keep
   today's text answer for clients without it. With item 3, the agent could
   build the screen it shows.
5. **A better default layout for several outputs.** Three outputs share one row
   today, which squeezes charts and cuts off text. Charts and tables should get
   the width they need without a `mosaic`.
6. **Working without public CDNs.** The deployment guide lists the hosts a page
   needs. Next: the default theme and the page's own icons come with the package,
   and `theme=` takes your own CSS file (#455).
7. **A comparison page in the docs.** The same small app in Fast Dash, Streamlit
   and Gradio, with honest trade-offs.
8. **Live updates for a connected agent.** Tell an agent when a person changes
   the page, so it needn't keep asking (#398), and can refresh the screen to
   match.

Recently done: a real demo app, from a CSV to a summary to share
(`examples/csv_report`), async callbacks (#489), agent changes in every open tab (#506), a
table of what each input passes, type to filter long dropdowns (#500), and a
check that a deployed app really streams (#352).
