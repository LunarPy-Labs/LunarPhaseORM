# Tutorial

This tutorial teaches LunarPhaseORM one step at a time. You will build the database of a small **blog**: authors who write posts. Every chapter adds one idea, explains it in plain words, and shows the exact output you should see.

## What you need

- **Python 3.9 or newer.** Check with `python --version` (on Windows: `py --version`).
- **A terminal** (Terminal on macOS, PowerShell on Windows) and a code editor.
- **Basic Python:** variables, functions, classes, lists and dictionaries.

You do **not** need to know SQL, `async`/`await` or another ORM. The tutorial explains what you need, when you need it.

## How to follow along

1. Read the explanation.
2. Type the code yourself, or copy it with the button in the top-right corner of each code block.
3. Run it and compare what you see with the **Output** block.

Every program and every output in this tutorial is run automatically by the project's tests, so if your output differs, something in your code differs too. Each chapter ends with the mistakes beginners make most often, with the exact error message and the fix.

## Chapters

| Chapter | You will learn |
|---|---|
| [1. Your first program](01-first-program.md) | Install LunarPhaseORM, connect to a database, and what `async` and `await` mean |
| [2. Models and migrations](02-models-and-migrations.md) | Describe tables as Python classes and create them with migrations |
| [3. Create, read, update, delete](03-crud.md) | Save, load, change and delete rows, and see the SQL that runs |
| [4. Finding data](04-finding-data.md) | Filter, combine conditions, sort, count and split results into pages |
| [5. Relations between tables](05-relations.md) | Go from a post to its author and back, and why loops do not cause "N+1" queries |
| [6. Changing your models](06-changing-models.md) | Add columns and tables, many-to-many tags, and undo a migration |
| [7. Transactions](07-transactions.md) | Make several changes succeed or fail together, and let a Unit of Work save for you |
| [8. A web API with FastAPI](08-web-api.md) | Build and try a small API on top of everything above |
| [9. Testing and sample data](09-testing.md) | Factories, seeders, and automated tests of the API with pytest |
| [10. Going to production](10-production.md) | PostgreSQL or MySQL, configuration, deployments, the connection pool, and a checklist |

After the tutorial, [How it works](../concepts/how-it-works.md) explains what happens inside LunarPhaseORM, and the [Glossary](../concepts/glossary.md) lists every term.

!!! tip "Already know an ORM?"

    Each chapter ends with **Coming from Laravel?** and **Coming from Django or SQLAlchemy?** boxes that map what you know to LunarPhaseORM. Skim the explanations, run the code, and read those boxes.
