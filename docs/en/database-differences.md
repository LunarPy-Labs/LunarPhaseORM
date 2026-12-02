# Database differences

LunarPhaseORM compiles the same query for SQLite, PostgreSQL and MySQL. This page lists what the ORM makes identical on all three, which options give one result everywhere when you ask for them, and what still follows each database's own rules.

All of it is checked by the test suite against SQLite, MySQL 8.4 and PostgreSQL 17 (`tests/test_query_fuzz.py`, `tests/test_dialect_consistency.py`).

---

## Same on every database

| Topic | Behavior |
|---|---|
| `== None` / `!= None` | Compile to `IS NULL` / `IS NOT NULL`. |
| Empty `in_([])` | Matches nothing (`not_in([])` matches everything) instead of a syntax error. |
| Division | `/` is true division (`7 / 2` is `3.5`). Dividing by zero gives `NULL`; PostgreSQL would raise an error. |
| Aggregate types | `Count` → `int`, `Avg` → `float` at full precision, `Sum` → `int` over integer columns and `float` over float columns, `Min` / `Max` → the column's type. Without this, MySQL returns `Decimal` and rounds `AVG` to 4 decimals, and PostgreSQL returns `Decimal`. |
| `values()` types | Model columns are converted as on instances: `datetime` (text on SQLite otherwise), `bool` (`0` / `1` on SQLite and MySQL otherwise), decoded JSON. |
| `update()` / `delete()` count | The number of matching rows. MySQL normally counts only rows whose values changed. |
| JSON `null` | Behaves like SQL `NULL` and like a missing key. |
| JSON comparisons | Numbers compare as numbers and strings as strings (case-sensitive). |
| `Sum` / `Min` / `Max` over a JSON path | `int` for whole numbers, else `float`. On MySQL, `Min` / `Max` would otherwise return JSON text. |
| Set operations | `a.union(b).intersect(c)` is evaluated left to right; PostgreSQL and MySQL otherwise give `INTERSECT` higher precedence. |
| `offset()` without `limit()` | Valid everywhere; SQLite and MySQL need a `LIMIT`, which is added for you. |
| `?` inside SQL text | Only placeholders are converted to `$1` / `%s`; a `?` inside a string literal in `Raw()` is left alone. |

---

## Same result when you ask for it

The defaults keep each database's native behavior, so existing queries do not change meaning. Use these options when the result must not depend on the database:

| Need | Use |
|---|---|
| Case-insensitive pattern match | `User.name.ilike("ad%")` or `.like("ad%", case_sensitive=False)` |
| Case-sensitive pattern match | `User.name.like("Ad%", case_sensitive=True)` |
| A literal `%` or `_` in a pattern | Escape it with a backslash in `ilike()` / `case_sensitive=`: `ilike("100\\%")` |
| Case-insensitive equality | `User.email.lower() == "ada@example.com"` (compare with a lowercase value) |
| NULLs first or last | `order_by("last_login", "desc", nulls="last")` |
| Case-insensitive sort | `order_by(User.name.lower())` |

`ilike()` and `case_sensitive=` change only case rules: accents still count everywhere, so `"café"` does not match `"cafe"`. On MySQL they use the `utf8mb4_bin` collation, which needs a `utf8mb4` connection (the default).

---

## Still database-specific

### Case and accents in `==`, plain `like()` and sorting

| Expression | SQLite | PostgreSQL | MySQL (default `utf8mb4_0900_ai_ci`) |
|---|---|---|---|
| `name == "ada"` matches `"Ada"` | no | no | yes |
| `name.like("ada%")` matches `"Ada"` | yes | no | yes |
| `name.like("cafe")` matches `"café"` | no | no | yes (accent-insensitive) |
| `data["name"].like("ada%")` matches `"Ada"` | yes | no | no (JSON text is binary) |
| `\` in plain `like()` | literal character | escape | escape |
| `ilike("école")` / `lower()` on `"ÉCOLE"` | no match (folds ASCII only) | match | match |
| `order_by("name")` | byte order (`"B"` before `"a"`) | database collation (`en_US`: alphabetical, ignores punctuation at first) | collation (case-insensitive) |

SQLite's `lower()` / `upper()` and case-insensitive `LIKE` only fold ASCII letters, unless SQLite was built with the ICU extension.

### NULL order without `nulls=`

| | SQLite | PostgreSQL | MySQL |
|---|---|---|---|
| `order_by(col)` (ascending) | NULLs first | NULLs last | NULLs first |
| `order_by(col, "desc")` | NULLs last | NULLs first | NULLs last |

### Other differences

- **Foreign keys** (`ForeignKeyField`) are enforced on all three.
- **Changing columns:** PostgreSQL uses `ALTER COLUMN` and MySQL `MODIFY COLUMN`. SQLite has neither, so migrations rebuild the table, with foreign keys off (see [Migrations](migrations-cli.md#sqlite-table-rebuilds)).
- **Generated keys in `bulk_create()`**: set on PostgreSQL and SQLite 3.35+, not on MySQL (the instances keep `None`).
- **`INTERSECT` / `EXCEPT`** need MySQL 8.0.31 or newer.
- **Column types** used by migrations: `FloatField` is `REAL` (8 bytes on SQLite and MySQL) and `DOUBLE PRECISION` on PostgreSQL; `DateTimeField` is ISO-8601 text on SQLite, `TIMESTAMP` on PostgreSQL and `DATETIME` on MySQL; `JSONField` is `JSONB` on PostgreSQL.
- **`Raw()` SQL** is sent as written, so it follows the database's syntax and rules.
- **Migrations** contain SQL for the database they were generated against (`AUTOINCREMENT` on SQLite, `SERIAL` on PostgreSQL, `AUTO_INCREMENT` on MySQL), so generate them on the kind of database you deploy to ([Going to production](tutorial/10-production.md#migrations-belong-to-one-kind-of-database)).
- **Time zones:** `DateTimeField` stores values as they are. Datetimes with a time zone are not converted to UTC, so on SQLite they compare and sort as text, and mixing them with naive values gives wrong results. Store naive UTC datetimes.
