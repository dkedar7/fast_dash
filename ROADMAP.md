# Roadmap

What we plan to work on next, ordered by how much each item should help someone
new choose Fast Dash and succeed with it. Bugs come first and aren't listed.
Comments and pull requests are welcome; please comment on the issue before
starting, so two people don't do the same work.

1. **Say who Fast Dash is for on the README's first screen.** Lead with "one
   function, usable by people and by AI agents", and say when Streamlit or
   Gradio is the better choice.
2. **Async callbacks.** An `async def` function should work like any other,
   including one that reuses an HTTP or LLM client between runs (#489, #492).
3. **A real demo app.** One everyday task from start to finish, such as
   "upload a CSV, group it, share the chart", as a runnable example linked from
   the README.
4. **A better default layout for several outputs.** Three outputs share one row
   today, which squeezes charts and cuts off text. Charts and tables should get
   the width they need without a `mosaic`.
5. **Document what each input gives your function.** For example, `DateRange`
   passes two ISO date strings. One table: component, value, example.
6. **Working without public CDNs.** List the hosts a page needs, then let an app
   serve its own styles, icons and fonts (#455).
7. **A comparison page in the docs.** The same small app in Fast Dash, Streamlit
   and Gradio, with honest trade-offs.
8. **Live updates for a connected agent.** Tell an agent when a person changes
   the page, so it needn't keep asking (#398).

Recently done: type to filter long dropdowns (#500).
