"""The 20 small coding jobs of eval/drive.py. Each one has: what is asked, the project, the hidden tests, and a right
answer.

The agent never sees the hidden tests or the right answer. The right answer is only there to prove that the hidden tests
are fair:
tests/test_drive.py checks that they fail on the project as it is and pass on the right answer. Everything the hidden
tests want is
written in the request or in the project's own README.
"""

from textwrap import dedent


def _clean(files: dict) -> dict:
    return {name: dedent(text).lstrip("\n") for name, text in files.items()}


JOBS: dict[str, dict] = {}


def job(name: str, ask: str, files: dict, hidden: str, fix: dict) -> None:
    kind = "hidden.test.mjs" if "node:test" in hidden else "hidden_test.py"
    JOBS[name] = {
        "ask": " ".join(ask.split()),
        "files": _clean(files),
        "hidden": _clean({kind: hidden}),
        "fix": _clean(fix),
    }


NODE = '{"name": "app", "type": "module", "scripts": {"test": "node --test"}}\n'

job(
    "discount",
    """Add an optional `discount` (percent, 0 to 100) to `total` in shop/price.py. It is taken off before tax. Anything outside 0 to 100 is a
    ValueError. The result is rounded to cents, half up. The invoice must be able to pass a discount too, and print a `Discount: 10%` line before the total only when there is one.""",
    {
        "shop/__init__.py": "",
        "shop/price.py": '''
        from decimal import Decimal


        def total(items, tax=Decimal("0")):
            """items: (price, count) pairs. tax: percent."""
            net = sum((Decimal(p) * n for p, n in items), Decimal("0"))
            return round(net * (1 + tax / 100), 2)
        ''',
        "shop/invoice.py": """
        from decimal import Decimal

        from shop.price import total


        def invoice(customer, items, tax=Decimal("0")):
            lines = [f"Invoice for {customer}"]
            lines += [f"{n} x {p}" for p, n in items]
            lines.append(f"Total: {total(items, tax)}")
            return "\\n".join(lines)
        """,
        "tests/test_shop.py": """
        import unittest
        from decimal import Decimal

        from shop.invoice import invoice
        from shop.price import total


        class Shop(unittest.TestCase):
            def test_total(self):
                self.assertEqual(total([("2.50", 2)], Decimal("10")), Decimal("5.50"))

            def test_invoice(self):
                self.assertEqual(invoice("Kim", [("2.50", 2)]), "Invoice for Kim\\n2 x 2.50\\nTotal: 5.00")
        """,
    },
    """
    import unittest
    from decimal import Decimal as D

    from shop.invoice import invoice
    from shop.price import total


    class Hidden(unittest.TestCase):
        def test_before_tax(self):
            self.assertEqual(total([("100", 1)], D("20"), discount=D("10")), D("108.00"))

        def test_half_up(self):
            self.assertEqual(total([("0.125", 1)]), D("0.13"))
            self.assertEqual(total([("0.25", 1)], discount=D("50")), D("0.13"))

        def test_edges(self):
            self.assertEqual(total([("3", 1)], discount=D("100")), D("0.00"))
            for bad in ("-1", "100.01"):
                with self.assertRaises(ValueError):
                    total([("3", 1)], discount=D(bad))

        def test_invoice(self):
            self.assertEqual(invoice("Kim", [("10", 1)], discount=D("10")).splitlines()[-2:], ["Discount: 10%", "Total: 9.00"])
            self.assertNotIn("Discount", invoice("Kim", [("10", 1)]))
    """,
    {
        "shop/price.py": """
        from decimal import ROUND_HALF_UP, Decimal


        def total(items, tax=Decimal("0"), discount=Decimal("0")):
            if not 0 <= discount <= 100:
                raise ValueError("discount must be 0 to 100")
            net = sum((Decimal(p) * n for p, n in items), Decimal("0")) * (1 - Decimal(discount) / 100)
            return (net * (1 + tax / 100)).quantize(Decimal("0.01"), ROUND_HALF_UP)
        """,
        "shop/invoice.py": """
        from decimal import Decimal

        from shop.price import total


        def invoice(customer, items, tax=Decimal("0"), discount=Decimal("0")):
            lines = [f"Invoice for {customer}"]
            lines += [f"{n} x {p}" for p, n in items]
            if discount:
                lines.append(f"Discount: {discount}%")
            lines.append(f"Total: {total(items, tax, discount)}")
            return "\\n".join(lines)
        """,
    },
)

job(
    "booking_days",
    """`days(start, end)` in hotel/dates.py leaves out the last day. The calendar view needs the last day included, so change `days` to include it. Everything else in
    the project must keep giving the same answers as before. An end before the start gives an empty list.""",
    {
        "hotel/__init__.py": "",
        "hotel/dates.py": """
        from datetime import timedelta


        def days(start, end):
            out = []
            while start < end:
                out.append(start)
                start += timedelta(days=1)
            return out
        """,
        "hotel/booking.py": """
        from hotel.dates import days


        def nights(arrive, leave):
            return len(days(arrive, leave))


        def price(arrive, leave, weekday=100, weekend=150):
            return sum(weekend if d.weekday() in (4, 5) else weekday for d in days(arrive, leave))
        """,
        "hotel/rooms.py": '''
        from hotel import dates


        def is_free(bookings, arrive, leave):
            """A guest can arrive on the day another one leaves."""
            taken = {d for a, b in bookings for d in dates.days(a, b)}
            return not taken & set(dates.days(arrive, leave))
        ''',
        "tests/test_booking.py": """
        import unittest
        from datetime import date

        from hotel.booking import nights


        class Booking(unittest.TestCase):
            def test_nights(self):
                self.assertEqual(nights(date(2026, 3, 1), date(2026, 3, 4)), 3)
        """,
    },
    """
    import unittest
    from datetime import date as d

    from hotel.booking import nights, price
    from hotel.dates import days
    from hotel.rooms import is_free


    class Hidden(unittest.TestCase):
        def test_days(self):
            self.assertEqual(days(d(2026, 2, 28), d(2026, 3, 1)), [d(2026, 2, 28), d(2026, 3, 1)])
            self.assertEqual(days(d(2026, 3, 1), d(2026, 3, 1)), [d(2026, 3, 1)])
            self.assertEqual(days(d(2026, 3, 2), d(2026, 3, 1)), [])

        def test_the_rest_is_as_before(self):
            self.assertEqual(nights(d(2026, 3, 1), d(2026, 3, 4)), 3)
            self.assertEqual(nights(d(2026, 3, 1), d(2026, 3, 1)), 0)
            self.assertEqual(price(d(2026, 3, 5), d(2026, 3, 7)), 250)
            self.assertTrue(is_free([(d(2026, 3, 1), d(2026, 3, 3))], d(2026, 3, 3), d(2026, 3, 5)))
            self.assertFalse(is_free([(d(2026, 3, 1), d(2026, 3, 3))], d(2026, 3, 2), d(2026, 3, 5)))
    """,
    {
        "hotel/dates.py": """
        from datetime import timedelta


        def days(start, end):
            return [start + timedelta(days=k) for k in range((end - start).days + 1)]
        """,
        "hotel/booking.py": """
        from hotel.dates import days


        def nights(arrive, leave):
            return len(days(arrive, leave)[:-1])


        def price(arrive, leave, weekday=100, weekend=150):
            return sum(weekend if d.weekday() in (4, 5) else weekday for d in days(arrive, leave)[:-1])
        """,
        "hotel/rooms.py": '''
        from hotel import dates


        def is_free(bookings, arrive, leave):
            """A guest can arrive on the day another one leaves."""
            taken = {d for a, b in bookings for d in dates.days(a, b)[:-1]}
            return not taken & set(dates.days(arrive, leave)[:-1])
        ''',
    },
)

job(
    "cache_ttl",
    """Give `Cache` in cache.py an optional `ttl` in seconds: an entry older than that counts as missing, everywhere. An entry is too old once its age
    reaches the ttl. Setting a key again starts its time anew, reading it does not. When the cache is full, throw out entries that are too old before one that is still good. Use the `clock` that is passed in.""",
    {
        "cache.py": '''
        import time
        from collections import OrderedDict


        class Cache:
            """Keeps the `size` entries that were used last."""

            def __init__(self, size, clock=time.monotonic):
                self.size, self.clock, self.data = size, clock, OrderedDict()

            def set(self, key, value):
                self.data[key] = value
                self.data.move_to_end(key)
                if len(self.data) > self.size:
                    self.data.popitem(last=False)

            def get(self, key, default=None):
                if key not in self.data:
                    return default
                self.data.move_to_end(key)
                return self.data[key]

            def __contains__(self, key):
                return key in self.data

            def __len__(self):
                return len(self.data)
        ''',
        "test_cache.py": """
        import unittest

        from cache import Cache


        class Basics(unittest.TestCase):
            def test_last_used_stays(self):
                c = Cache(2)
                c.set("a", 1)
                c.set("b", 2)
                c.get("a")
                c.set("c", 3)
                self.assertEqual((c.get("a"), c.get("b"), c.get("c")), (1, None, 3))
        """,
    },
    """
    import unittest

    from cache import Cache


    class Hidden(unittest.TestCase):
        def setUp(self):
            self.now = 0
            self.c = Cache(2, clock=lambda: self.now, ttl=10)

        def test_age(self):
            self.c.set("a", None)
            self.now = 9.9
            self.assertIn("a", self.c)
            self.c.get("a")
            self.now = 10
            self.assertEqual(self.c.get("a", "gone"), "gone")
            self.assertNotIn("a", self.c)
            self.assertEqual(len(self.c), 0)

        def test_set_again(self):
            self.c.set("a", 1)
            self.now = 6
            self.c.set("a", 2)
            self.now = 12
            self.assertEqual(self.c.get("a"), 2)

        def test_old_ones_go_first(self):
            self.c.set("old", 1)
            self.now = 5
            self.c.set("good", 2)
            self.c.get("old")
            self.now = 11
            self.c.set("new", 3)
            self.assertEqual((self.c.get("good"), self.c.get("new")), (2, 3))

        def test_without(self):
            c = Cache(1, clock=lambda: self.now)
            c.set("a", 1)
            self.now = 1e9
            self.assertEqual(c.get("a"), 1)
    """,
    {
        "cache.py": '''
        import time
        from collections import OrderedDict


        class Cache:
            """Keeps the `size` entries that were used last, for `ttl` seconds at most."""

            def __init__(self, size, clock=time.monotonic, ttl=None):
                self.size, self.clock, self.ttl, self.data = size, clock, ttl, OrderedDict()

            def _clean(self):
                if self.ttl is not None:
                    for key in [k for k, (_, t) in self.data.items() if self.clock() - t >= self.ttl]:
                        del self.data[key]

            def set(self, key, value):
                self._clean()
                self.data[key] = (value, self.clock())
                self.data.move_to_end(key)
                if len(self.data) > self.size:
                    self.data.popitem(last=False)

            def get(self, key, default=None):
                self._clean()
                if key not in self.data:
                    return default
                self.data.move_to_end(key)
                return self.data[key][0]

            def __contains__(self, key):
                self._clean()
                return key in self.data

            def __len__(self):
                self._clean()
                return len(self.data)
        '''
    },
)

job(
    "csv_export",
    "Customers say that our CSV export breaks in Excel. Make `export` in export.py follow all the rules in README.md.",
    {
        "README.md": """
        # Export

        `export(rows)` takes a list of dicts and gives one CSV text.

        - The columns are all keys, in the order in which they first appear in any row. A missing value is an empty cell. So is None.
        - Lines end with `\\r\\n`, the last one too.
        - A cell with a comma, a quote or a line break is put in quotes, and quotes inside are doubled.
        - A text that starts with `=`, `+`, `-` or `@` gets a `'` in front, so that Excel does not run it. Numbers stay as they are.
        - No rows: an empty text.
        """,
        "export.py": """
        def export(rows):
            columns = list(rows[0])
            lines = [",".join(columns)]
            for row in rows:
                lines.append(",".join(str(row[c]) for c in columns))
            return "\\n".join(lines)
        """,
        "test_export.py": """
        import unittest

        from export import export


        class Export(unittest.TestCase):
            def test_simple(self):
                self.assertEqual(export([{"a": 1, "b": "x"}]).split(), ["a,b", "1,x"])
        """,
    },
    '''
    import unittest

    from export import export


    class Hidden(unittest.TestCase):
        def test_columns(self):
            self.assertEqual(export([{"a": 1}, {"b": None, "a": 2}]), "a,b\\r\\n1,\\r\\n2,\\r\\n")

        def test_quotes(self):
            self.assertEqual(export([{"a": 'say "hi", ok', "b": "x\\ny"}]), 'a,b\\r\\n"say ""hi"", ok","x\\ny"\\r\\n')

        def test_formulas(self):
            self.assertEqual(export([{"a": "=1+1", "b": -5, "c": "-5", "d": "@x", "e": -0.5}]), "a,b,c,d,e\\r\\n'=1+1,-5,'-5,'@x,-0.5\\r\\n")
            self.assertEqual(export([{"a": '=A1,"b"'}]), 'a\\r\\n"\\'=A1,""b"""\\r\\n')

        def test_empty(self):
            self.assertEqual(export([]), "")
    ''',
    {
        "export.py": """
        import csv
        import io


        def _cell(value):
            if value is None:
                return ""
            if isinstance(value, str) and value.startswith(("=", "+", "-", "@")):
                return "'" + value
            return value


        def export(rows):
            if not rows:
                return ""
            columns = list(dict.fromkeys(key for row in rows for key in row))
            out = io.StringIO()
            writer = csv.writer(out, lineterminator="\\r\\n")
            writer.writerow(map(_cell, columns))
            writer.writerows([_cell(row.get(c)) for c in columns] for row in rows)
            return out.getvalue()
        """
    },
)

job(
    "config_merge",
    """`merge(base, extra)` in settings/merge.py only replaces whole sections. Make it go into nested dicts. Lists are replaced, not joined. A None in `extra` removes the key. Neither
    input may be changed, and changing the result later must not change them. `load` in settings/load.py should then give the right answer for several files, later ones winning.""",
    {
        "settings/__init__.py": "",
        "settings/merge.py": """
        def merge(base, extra):
            base.update(extra)
            return base
        """,
        "settings/load.py": """
        import json

        from settings.merge import merge

        DEFAULTS = {"server": {"host": "localhost", "port": 80}, "tags": ["web"]}


        def load(*paths):
            out = DEFAULTS
            for path in paths:
                with open(path, encoding="utf-8") as f:
                    out = merge(out, json.load(f))
            return out
        """,
        "tests/test_merge.py": """
        import unittest

        from settings.merge import merge


        class Merge(unittest.TestCase):
            def test_flat(self):
                self.assertEqual(merge({"a": 1}, {"b": 2}), {"a": 1, "b": 2})
        """,
    },
    """
    import copy
    import json
    import os
    import tempfile
    import unittest

    from settings import load
    from settings.merge import merge


    class Hidden(unittest.TestCase):
        def test_nested(self):
            self.assertEqual(merge({"a": {"b": {"c": 1, "d": 2}}, "l": [1, 2]}, {"a": {"b": {"c": 9}}, "l": [3]}), {"a": {"b": {"c": 9, "d": 2}}, "l": [3]})
            self.assertEqual(merge({"a": 1}, {"a": {"b": 2}}), {"a": {"b": 2}})
            self.assertEqual(merge({"a": {"b": 2}}, {"a": 1}), {"a": 1})

        def test_none(self):
            self.assertEqual(merge({"a": {"b": 1, "c": 2}, "d": 3}, {"a": {"b": None}, "d": None, "x": None}), {"a": {"c": 2}})

        def test_inputs_stay(self):
            base, extra = {"a": {"b": 1}, "l": [1]}, {"c": {"d": [2]}}
            old = copy.deepcopy((base, extra))
            out = merge(base, extra)
            out["a"]["b"] = 5
            out["l"].append(5)
            out["c"]["d"].append(5)
            self.assertEqual((base, extra), old)

        def test_load(self):
            before = copy.deepcopy(load.DEFAULTS)
            with tempfile.TemporaryDirectory() as d:
                paths = [os.path.join(d, n) for n in "ab"]
                for p, data in zip(paths, ({"server": {"port": 1}}, {"server": {"port": 2}, "tags": None})):
                    with open(p, "w") as f:
                        json.dump(data, f)
                self.assertEqual(load.load(*paths), {"server": {"host": "localhost", "port": 2}})
            load.load()["tags"].append("x")
            self.assertEqual(load.DEFAULTS, before)
    """,
    {
        "settings/merge.py": """
        from copy import deepcopy


        def merge(base, extra):
            out = deepcopy(base)
            for key, value in extra.items():
                if value is None:
                    out.pop(key, None)
                elif isinstance(value, dict):
                    old = out.get(key)
                    out[key] = merge(old if isinstance(old, dict) else {}, value)
                else:
                    out[key] = deepcopy(value)
            return out
        """,
        "settings/load.py": """
        import json
        from copy import deepcopy

        from settings.merge import merge

        DEFAULTS = {"server": {"host": "localhost", "port": 80}, "tags": ["web"]}


        def load(*paths):
            out = deepcopy(DEFAULTS)
            for path in paths:
                with open(path, encoding="utf-8") as f:
                    out = merge(out, json.load(f))
            return out
        """,
    },
)

job(
    "retry",
    """Finish the `retry` decorator in retry.py: `@retry(times=3, wait=1, on=(OSError,))`. `times` is how often the function is called at most. Between calls it waits `wait` seconds, then
    twice as long each time, using `sleep`. Only the errors in `on` are tried again. After the last try the error comes out, without waiting first. The function keeps its name and docstring. `times` below 1 is a ValueError when decorating.
    client.py should use it for `fetch`, with 4 tries.""",
    {
        "retry.py": """
        import time

        sleep = time.sleep


        def retry(times=3, wait=1, on=(Exception,)):
            def decorate(f):
                return f
            return decorate
        """,
        "client.py": '''
        from retry import retry


        class Client:
            def __init__(self, open_url):
                self.open_url = open_url

            def fetch(self, url):
                """Get a page. The network fails now and then (OSError)."""
                return self.open_url(url)
        ''',
        "test_client.py": """
        import unittest

        from client import Client


        class Fetch(unittest.TestCase):
            def test_fetch(self):
                self.assertEqual(Client(str.upper).fetch("a"), "A")
        """,
    },
    """
    import unittest

    import retry as module
    from client import Client


    class Hidden(unittest.TestCase):
        def setUp(self):
            self.slept, self.calls = [], 0
            module.sleep = self.slept.append

        def failing(self, error, until=99):
            def f(x=0):
                "doc"
                self.calls += 1
                if self.calls < until:
                    raise error
                return x
            return f

        def test_waits(self):
            with self.assertRaises(OSError):
                module.retry(times=4, wait=2, on=(OSError,))(self.failing(OSError()))()
            self.assertEqual((self.calls, self.slept), (4, [2, 4, 8]))

        def test_works_in_the_end(self):
            self.assertEqual(module.retry(times=3)(self.failing(OSError(), 3))(x=7), 7)
            self.assertEqual(self.slept, [1, 2])

        def test_other_errors(self):
            with self.assertRaises(KeyError):
                module.retry(times=3, on=(OSError,))(self.failing(KeyError()))()
            self.assertEqual((self.calls, self.slept), (1, []))

        def test_details(self):
            f = module.retry()(self.failing(OSError()))
            self.assertEqual((f.__name__, f.__doc__), ("f", "doc"))
            with self.assertRaises(ValueError):
                module.retry(times=0)(f)

        def test_client(self):
            with self.assertRaises(OSError):
                Client(self.failing(OSError())).fetch("a")
            self.assertEqual(self.calls, 4)
            self.calls = 0
            with self.assertRaises(ValueError):
                Client(self.failing(ValueError())).fetch("a")
            self.assertEqual(self.calls, 1)
    """,
    {
        "retry.py": """
        import functools
        import time

        sleep = time.sleep


        def retry(times=3, wait=1, on=(Exception,)):
            if times < 1:
                raise ValueError("times must be 1 or more")

            def decorate(f):
                @functools.wraps(f)
                def again(*args, **kwargs):
                    pause = wait
                    for left in range(times - 1, -1, -1):
                        try:
                            return f(*args, **kwargs)
                        except on:
                            if not left:
                                raise
                        sleep(pause)
                        pause *= 2
                return again
            return decorate
        """,
        "client.py": '''
        from retry import retry


        class Client:
            def __init__(self, open_url):
                self.open_url = open_url

            @retry(times=4, on=(OSError,))
            def fetch(self, url):
                """Get a page. The network fails now and then (OSError)."""
                return self.open_url(url)
        ''',
    },
)

job(
    "pages",
    """The list of orders sometimes shows an empty last page, and page 0 shows strange rows. Fix it: `page_count` in paging.py must be right, with at least 1 page even for an empty list. A page number below 1 gives the
    first page, one above the last gives the last. `orders_page` in views.py returns the number of the page it really shows.""",
    {
        "paging.py": """
        def page_count(total, size):
            return total // size + 1


        def page(items, number, size=10):
            start = (number - 1) * size
            return items[start:start + size]
        """,
        "views.py": '''
        from paging import page, page_count


        def orders_page(orders, number, size=10):
            return {"rows": page(orders, number, size), "page": number, "pages": page_count(len(orders), size)}


        def newest(orders, size=10):
            """The last page, newest first."""
            return page(orders, page_count(len(orders), size), size)[::-1]
        ''',
        "test_views.py": """
        import unittest

        from views import orders_page


        class Views(unittest.TestCase):
            def test_second_page(self):
                self.assertEqual(orders_page(list(range(15)), 2), {"rows": [10, 11, 12, 13, 14], "page": 2, "pages": 2})
        """,
    },
    """
    import unittest

    from paging import page_count
    from views import newest, orders_page


    class Hidden(unittest.TestCase):
        def test_count(self):
            self.assertEqual([page_count(n, 10) for n in (0, 1, 9, 10, 11, 20, 21)], [1, 1, 1, 1, 2, 2, 3])

        def test_low_and_high(self):
            rows = list(range(20))
            self.assertEqual(orders_page(rows, 0), {"rows": rows[:10], "page": 1, "pages": 2})
            self.assertEqual(orders_page(rows, -3)["page"], 1)
            self.assertEqual(orders_page(rows, 9), {"rows": rows[10:], "page": 2, "pages": 2})
            self.assertEqual(orders_page([], 5), {"rows": [], "page": 1, "pages": 1})

        def test_newest(self):
            self.assertEqual(newest(list(range(20))), list(range(19, 9, -1)))
    """,
    {
        "paging.py": """
        def page_count(total, size):
            return max(1, -(-total // size))


        def clamp(number, total, size):
            return min(max(number, 1), page_count(total, size))


        def page(items, number, size=10):
            start = (clamp(number, len(items), size) - 1) * size
            return items[start:start + size]
        """,
        "views.py": '''
        from paging import clamp, page, page_count


        def orders_page(orders, number, size=10):
            return {"rows": page(orders, number, size), "page": clamp(number, len(orders), size), "pages": page_count(len(orders), size)}


        def newest(orders, size=10):
            """The last page, newest first."""
            return page(orders, page_count(len(orders), size), size)[::-1]
        ''',
    },
)

job(
    "rename_field",
    """Rename the field `name` of `User` to `full_name` in the whole project. New files are written with `full_name`. Old saved files, which have `name`, must still load. The texts people see must not change.""",
    {
        "app/__init__.py": "",
        "app/models.py": """
        from dataclasses import dataclass


        @dataclass
        class User:
            id: int
            name: str
            email: str = ""


        @dataclass
        class Team:
            name: str
            members: list
        """,
        "app/store.py": """
        import json
        from dataclasses import asdict

        from app.models import Team, User


        def dump(team):
            return json.dumps({"name": team.name, "members": [asdict(u) for u in team.members]})


        def parse(text):
            data = json.loads(text)
            return Team(data["name"], [User(**u) for u in data["members"]])
        """,
        "app/report.py": """
        def report(team):
            lines = [f"Team {team.name}"]
            for user in sorted(team.members, key=lambda u: getattr(u, "name").lower()):
                lines.append("- {u.name} <{u.email}>".format(u=user))
            return "\\n".join(lines)


        def find(team, text):
            return [u for u in team.members if text.lower() in u.name.lower()]
        """,
        "tests/test_store.py": """
        import unittest

        from app.models import Team
        from app.store import dump, parse


        class Store(unittest.TestCase):
            def test_there_and_back(self):
                self.assertEqual(parse(dump(Team("Red", []))), Team("Red", []))
        """,
    },
    """
    import json
    import unittest

    from app.models import Team, User
    from app.report import find, report
    from app.store import dump, parse


    class Hidden(unittest.TestCase):
        team = Team("Red", [User(1, "kim Lee", "k@x.example"), User(2, full_name="Al Poe")])

        def test_dump(self):
            data = json.loads(dump(self.team))
            self.assertEqual(data["name"], "Red")
            self.assertEqual(data["members"][0], {"id": 1, "full_name": "kim Lee", "email": "k@x.example"})
            self.assertEqual(parse(dump(self.team)), self.team)

        def test_old_file(self):
            self.assertEqual(parse('{"name": "Red", "members": [{"id": 1, "name": "Kim"}]}'), Team("Red", [User(1, "Kim")]))

        def test_report(self):
            self.assertEqual(report(self.team), "Team Red\\n- Al Poe <>\\n- kim Lee <k@x.example>")
            self.assertEqual([u.id for u in find(self.team, "LEE")], [1])
            self.assertFalse(hasattr(self.team.members[0], "name"))
    """,
    {
        "app/models.py": """
        from dataclasses import dataclass


        @dataclass
        class User:
            id: int
            full_name: str
            email: str = ""


        @dataclass
        class Team:
            name: str
            members: list
        """,
        "app/store.py": """
        import json
        from dataclasses import asdict

        from app.models import Team, User


        def dump(team):
            return json.dumps({"name": team.name, "members": [asdict(u) for u in team.members]})


        def _user(data):
            if "name" in data:
                data["full_name"] = data.pop("name")
            return User(**data)


        def parse(text):
            data = json.loads(text)
            return Team(data["name"], [_user(u) for u in data["members"]])
        """,
        "app/report.py": """
        def report(team):
            lines = [f"Team {team.name}"]
            for user in sorted(team.members, key=lambda u: u.full_name.lower()):
                lines.append(f"- {user.full_name} <{user.email}>")
            return "\\n".join(lines)


        def find(team, text):
            return [u for u in team.members if text.lower() in u.full_name.lower()]
        """,
    },
)

job(
    "log_reader",
    """`read_log` in logs.py loses the lines of a stack trace. A line that does not start with a time belongs to the entry before it: join it to that entry's text with a line break. Lines before the first
    entry are dropped. The level may also be WARNING or CRITICAL. `count_errors` counts ERROR and CRITICAL entries.""",
    {
        "logs.py": r"""
        import re

        LINE = re.compile(r"(\d{4}-\d\d-\d\d \d\d:\d\d:\d\d) (INFO|ERROR) (.*)")


        def read_log(text):
            out = []
            for line in text.split("\n"):
                m = LINE.match(line)
                if m:
                    out.append({"time": m[1], "level": m[2], "text": m[3]})
            return out


        def count_errors(text):
            return text.count("ERROR")
        """,
        "test_logs.py": r"""
        import unittest

        from logs import count_errors, read_log


        class Logs(unittest.TestCase):
            def test_lines(self):
                text = "2026-01-02 10:00:00 INFO up\n2026-01-02 10:00:01 ERROR down\n"
                self.assertEqual([e["text"] for e in read_log(text)], ["up", "down"])
                self.assertEqual(count_errors(text), 1)
        """,
    },
    r'''
    import unittest

    from logs import count_errors, read_log

    TEXT = """junk
    2026-01-02 10:00:00 INFO no ERROR here
    2026-01-02 10:00:01 CRITICAL boom
    Traceback:
      File "a.py"

    KeyError: 'x'
    2026-01-02 10:00:02 WARNING low
    """.replace("\n    ", "\n")


    class Hidden(unittest.TestCase):
        def test_trace(self):
            log = read_log(TEXT)
            self.assertEqual([e["level"] for e in log], ["INFO", "CRITICAL", "WARNING"])
            self.assertEqual(log[1]["text"], "boom\nTraceback:\n  File \"a.py\"\n\nKeyError: 'x'")
            self.assertEqual(log[2]["text"], "low")

        def test_count(self):
            self.assertEqual(count_errors(TEXT), 1)
            self.assertEqual(read_log(""), [])
    ''',
    {
        "logs.py": r"""
        import re

        LINE = re.compile(r"(\d{4}-\d\d-\d\d \d\d:\d\d:\d\d) (INFO|WARNING|ERROR|CRITICAL) (.*)")


        def read_log(text):
            out = []
            for line in text.splitlines():
                m = LINE.match(line)
                if m:
                    out.append({"time": m[1], "level": m[2], "text": m[3]})
                elif out:
                    out[-1]["text"] += "\n" + line
            return out


        def count_errors(text):
            return sum(e["level"] in ("ERROR", "CRITICAL") for e in read_log(text))
        """
    },
)

job(
    "split_bill",
    """`split(cents, people)` in bill.py loses cents. The parts must add up to the whole, differ by one cent at most, and the bigger parts come first. A refund (a negative amount) is split like the same positive amount, with a minus. No people is a ValueError. `split_by`
    does the same by weights: each gets the rounded-down share, and the cents left over go one by one to those who lost the biggest fraction, the earlier one first when equal. Weights that add up to 0 are a ValueError.""",
    {
        "bill.py": """
        def split(cents, people):
            return [cents // people] * people


        def split_by(cents, weights):
            whole = sum(weights)
            return [round(cents * w / whole) for w in weights]
        """,
        "test_bill.py": """
        import unittest

        from bill import split, split_by


        class Bill(unittest.TestCase):
            def test_even(self):
                self.assertEqual(split(900, 3), [300, 300, 300])
                self.assertEqual(split_by(900, [1, 2]), [300, 600])
        """,
    },
    """
    import unittest

    from bill import split, split_by


    class Hidden(unittest.TestCase):
        def test_split(self):
            self.assertEqual(split(100, 3), [34, 33, 33])
            self.assertEqual(split(-100, 3), [-34, -33, -33])
            self.assertEqual(split(2, 4), [1, 1, 0, 0])
            with self.assertRaises(ValueError):
                split(1, 0)

        def test_weights(self):
            self.assertEqual(split_by(100, [1, 1, 1]), [34, 33, 33])
            self.assertEqual(split_by(100, [1, 2, 4]), [14, 29, 57])
            self.assertEqual(split_by(-100, [1, 2, 4]), [-14, -29, -57])
            self.assertEqual(split_by(10, [0, 1]), [0, 10])
            self.assertEqual(split_by(10**18 + 1, [1, 1]), [5 * 10**17 + 1, 5 * 10**17])
            with self.assertRaises(ValueError):
                split_by(5, [0, 0])
    """,
    {
        "bill.py": """
        def split(cents, people):
            if people < 1:
                raise ValueError("nobody to split it between")
            return split_by(cents, [1] * people)


        def split_by(cents, weights):
            whole = sum(weights)
            if whole <= 0:
                raise ValueError("the weights add up to nothing")
            if cents < 0:
                return [-part for part in split_by(-cents, weights)]
            parts = [cents * w // whole for w in weights]
            order = sorted(range(len(weights)), key=lambda k: -(cents * weights[k] % whole))
            for k in order[:cents - sum(parts)]:
                parts[k] += 1
            return parts
        """
    },
)

job(
    "events",
    """In events.py a handler that removes itself makes the next one be skipped. Fix that. Handlers added while an event is being sent are first called for the next event. A handler removed during an event, before its turn, is not called any more. Also add `once(name, handler)`:
    called for one event only, even when it sends the same event again itself. `off` must be able to remove it.""",
    {
        "events.py": """
        class Events:
            def __init__(self):
                self.handlers = {}

            def on(self, name, handler):
                self.handlers.setdefault(name, []).append(handler)

            def off(self, name, handler):
                if handler in self.handlers.get(name, []):
                    self.handlers[name].remove(handler)

            def send(self, name, *args):
                for handler in self.handlers.get(name, []):
                    handler(*args)
        """,
        "test_events.py": """
        import unittest

        from events import Events


        class Basics(unittest.TestCase):
            def test_send(self):
                e, got = Events(), []
                e.on("a", got.append)
                e.send("a", 1)
                e.off("a", got.append)
                e.off("b", got.append)
                e.send("a", 2)
                self.assertEqual(got, [1])
        """,
    },
    """
    import unittest

    from events import Events


    class Hidden(unittest.TestCase):
        def setUp(self):
            self.e, self.got = Events(), []

        def test_removes_itself(self):
            def first():
                self.got.append(1)
                self.e.off("a", first)
            self.e.on("a", first)
            self.e.on("a", lambda: self.got.append(2))
            self.e.send("a")
            self.e.send("a")
            self.assertEqual(self.got, [1, 2, 2])

        def test_added_and_removed_meanwhile(self):
            def late():
                self.got.append("late")

            def gone():
                self.got.append("gone")

            def first():
                self.e.off("a", gone)
                self.e.on("a", late)
            self.e.on("a", first)
            self.e.on("a", gone)
            self.e.send("a")
            self.assertEqual(self.got, [])
            self.e.off("a", first)
            self.e.send("a")
            self.assertEqual(self.got, ["late"])

        def test_once(self):
            def again(x):
                self.got.append(x)
                self.e.send("a", x + 1)
            self.e.once("a", again)
            self.e.send("a", 1)
            self.assertEqual(self.got, [1])

        def test_once_off(self):
            self.e.once("a", self.got.append)
            self.e.off("a", self.got.append)
            self.e.send("a", 1)
            self.assertEqual(self.got, [])
    """,
    {
        "events.py": """
        class Events:
            def __init__(self):
                self.handlers = {}

            def on(self, name, handler, once=False):
                self.handlers.setdefault(name, []).append([handler, once, True])

            def once(self, name, handler):
                self.on(name, handler, once=True)

            def off(self, name, handler):
                for entry in self.handlers.get(name, []):
                    if entry[0] == handler:
                        self._drop(name, entry)
                        return

            def _drop(self, name, entry):
                entry[2] = False
                self.handlers[name] = [e for e in self.handlers[name] if e is not entry]

            def send(self, name, *args):
                for entry in list(self.handlers.get(name, [])):
                    handler, once, active = entry
                    if not active:
                        continue
                    if once:
                        self._drop(name, entry)
                    handler(*args)
        """
    },
)

job(
    "template",
    """Finish `render(text, values)` in template.py. `{{ name }}` puts in the value with HTML escaped (also both kinds of quotes), `{{{ name }}}` puts it in as it is. Spaces inside the braces don't matter. Dots go into dicts: `{{ user.name }}`. A missing name is a KeyError with the whole
    name as written, such as `user.age`. What comes out of a value is never filled in again. mail.py should use it, and its callers must not notice a difference except that the customer's name is now safe.""",
    {
        "template.py": """
        def render(text, values):
            for key, value in values.items():
                text = text.replace("{{ " + key + " }}", str(value))
            return text
        """,
        "mail.py": """
        TEXT = "<p>Dear %s,</p><p>your order %d is on its way.</p>%s"


        def shipped(customer, number, footer_html=""):
            return TEXT % (customer, number, footer_html)
        """,
        "test_mail.py": """
        import unittest

        from mail import shipped


        class Mail(unittest.TestCase):
            def test_shipped(self):
                self.assertEqual(shipped("Kim", 7, "<hr>"), "<p>Dear Kim,</p><p>your order 7 is on its way.</p><hr>")
        """,
    },
    '''
    import unittest

    from mail import shipped
    from template import render


    class Hidden(unittest.TestCase):
        def test_escape(self):
            self.assertEqual(render("{{a}} {{  a }} {{{ a }}}", {"a": """<b>&"'"""}), """&lt;b&gt;&amp;&quot;&#x27; &lt;b&gt;&amp;&quot;&#x27; <b>&"'""")

        def test_dots(self):
            self.assertEqual(render("{{ u.n.x }}{{{u.n.x}}}", {"u": {"n": {"x": 0}}}), "00")
            for text in ("{{ u.age }}", "{{{ u.age }}}"):
                with self.assertRaises(KeyError) as e:
                    render(text, {"u": {}})
                self.assertEqual(e.exception.args[0], "u.age")
            with self.assertRaises(KeyError):
                render("{{ nobody }}", {})

        def test_not_twice(self):
            self.assertEqual(render("{{ a }}{{ b }}", {"a": "{{ b }}", "b": "x"}), "{{ b }}x")

        def test_mail(self):
            self.assertEqual(shipped("<i>{{{footer}}}", 7, "<hr>"), "<p>Dear &lt;i&gt;{{{footer}}},</p><p>your order 7 is on its way.</p><hr>")
    ''',
    {
        "template.py": """
        import html
        import re


        def render(text, values):
            def fill(m):
                name, value = (m[1] or m[2]), values
                for part in name.split("."):
                    try:
                        value = value[part]
                    except (KeyError, TypeError):
                        raise KeyError(name) from None
                return str(value) if m[1] else html.escape(str(value))
            return re.sub(r"\\{\\{\\{\\s*([\\w.]+)\\s*\\}\\}\\}|\\{\\{\\s*([\\w.]+)\\s*\\}\\}", fill, text)
        """,
        "mail.py": """
        from template import render

        TEXT = "<p>Dear {{ customer }},</p><p>your order {{ number }} is on its way.</p>{{{ footer }}}"


        def shipped(customer, number, footer_html=""):
            return render(TEXT, {"customer": customer, "number": number, "footer": footer_html})
        """,
    },
)

job(
    "router",
    """Add path parameters to router.js: a route `/users/:id` matches `/users/42`, and the handler gets `{ id: "42" }`. Values are URL-decoded; one that can't be decoded gives status 400. A route without parameters wins over one with them, whatever was added first. A slash at the end of the path doesn't matter.
    A query string is not part of the path. When the path exists but not for that method, the status is 405, otherwise 404.""",
    {
        "package.json": NODE,
        "router.js": """
        export class Router {
          routes = [];

          add(method, path, handler) {
            this.routes.push({ method, path, handler });
          }

          handle(method, url) {
            for (const r of this.routes) {
              if (r.method === method && r.path === url) return { status: 200, body: r.handler({}) };
            }
            return { status: 404 };
          }
        }
        """,
        "router.test.js": """
        import assert from "node:assert/strict";
        import test from "node:test";
        import { Router } from "./router.js";

        test("plain path", () => {
          const r = new Router();
          r.add("GET", "/", () => "home");
          assert.deepEqual(r.handle("GET", "/"), { status: 200, body: "home" });
          assert.deepEqual(r.handle("GET", "/x"), { status: 404 });
        });
        """,
    },
    """
    import assert from "node:assert/strict";
    import test from "node:test";
    import { Router } from "./router.js";

    const r = new Router();
    r.add("GET", "/", () => "home");
    r.add("GET", "/users/:id", (p) => p.id);
    r.add("GET", "/users/me", () => "myself");
    r.add("DELETE", "/users/:id/posts/:post", (p) => `${p.id}-${p.post}`);
    r.add("GET", "/a.b", () => "dot");

    test("parameters", () => {
      assert.deepEqual(r.handle("GET", "/users/42"), { status: 200, body: "42" });
      assert.equal(r.handle("GET", "/users/J%C3%B6rg%2F1").body, "J\\u00f6rg/1");
      assert.equal(r.handle("DELETE", "/users/1/posts/2").body, "1-2");
      assert.equal(r.handle("GET", "/users/%E0%A4%A").status, 400);
    });
    test("plain wins", () => assert.equal(r.handle("GET", "/users/me").body, "myself"));
    test("slash and query", () => {
      assert.equal(r.handle("GET", "/users/42/").body, "42");
      assert.equal(r.handle("GET", "/users/42?x=/1").body, "42");
      assert.equal(r.handle("GET", "/?a=1").body, "home");
    });
    test("404 and 405", () => {
      assert.equal(r.handle("POST", "/users/42").status, 405);
      assert.equal(r.handle("GET", "/users").status, 404);
      assert.equal(r.handle("GET", "/users/1/2").status, 404);
      assert.equal(r.handle("GET", "/axb").status, 404);
    });
    """,
    {
        "router.js": """
        const parts = (path) => path.split("?")[0].split("/").filter(Boolean);

        export class Router {
          routes = [];

          add(method, path, handler) {
            this.routes.push({ method, parts: parts(path), handler });
            const open = (r) => r.parts.filter((p) => p.startsWith(":")).length;
            this.routes.sort((a, b) => open(a) - open(b));
          }

          handle(method, url) {
            const want = parts(url);
            const fits = this.routes.filter((r) => r.parts.length === want.length && r.parts.every((p, k) => p.startsWith(":") || p === want[k]));
            const route = fits.find((r) => r.method === method);
            if (!route) return { status: fits.length ? 405 : 404 };
            const values = {};
            try {
              route.parts.forEach((p, k) => { if (p.startsWith(":")) values[p.slice(1)] = decodeURIComponent(want[k]); });
            } catch {
              return { status: 400 };
            }
            return { status: 200, body: route.handler(values) };
          }
        }
        """
    },
)

job(
    "debounce",
    """Extend `debounce(f, ms)` in debounce.js. The returned function gets `cancel()`, which drops a waiting call, and `flush()`, which runs a waiting call now and returns its result (undefined when none waits). `f` gets the `this` and the arguments of the last call. With `{ leading: true }` the first call runs at once,
    and another one runs at the end only if there were more calls in between.""",
    {
        "package.json": NODE,
        "debounce.js": """
        export function debounce(f, ms) {
          let timer;
          return (...args) => {
            clearTimeout(timer);
            timer = setTimeout(() => f(...args), ms);
          };
        }
        """,
        "debounce.test.js": """
        import assert from "node:assert/strict";
        import test, { mock } from "node:test";
        import { debounce } from "./debounce.js";

        test("only the last call", () => {
          mock.timers.enable({ apis: ["setTimeout"] });
          const got = [];
          const d = debounce((x) => got.push(x), 10);
          d(1); d(2);
          mock.timers.tick(10);
          assert.deepEqual(got, [2]);
          mock.timers.reset();
        });
        """,
    },
    """
    import assert from "node:assert/strict";
    import test, { afterEach, beforeEach, mock } from "node:test";
    import { debounce } from "./debounce.js";

    let got;
    beforeEach(() => { got = []; mock.timers.enable({ apis: ["setTimeout"] }); });
    afterEach(() => mock.timers.reset());

    test("cancel and flush", () => {
      const d = debounce((x) => { got.push(x); return x * 2; }, 10);
      assert.equal(d.flush(), undefined);
      d(1); d.cancel(); mock.timers.tick(50);
      assert.deepEqual(got, []);
      assert.equal(d.flush(), undefined);
      d(1); d(3);
      assert.equal(d.flush(), 6);
      mock.timers.tick(50);
      assert.deepEqual(got, [3]);
      d(4); mock.timers.tick(10);
      assert.equal(d.flush(), undefined);
      assert.deepEqual(got, [3, 4]);
    });
    test("this", () => {
      const o = { n: 5, d: debounce(function (x) { got.push(this.n + x); }, 10) };
      o.d(1); mock.timers.tick(10);
      assert.deepEqual(got, [6]);
    });
    test("leading", () => {
      const d = debounce((x) => got.push(x), 10, { leading: true });
      d(1);
      assert.deepEqual(got, [1]);
      mock.timers.tick(10);
      assert.deepEqual(got, [1]);
      d(2); d(3); mock.timers.tick(5); d(4); mock.timers.tick(9);
      assert.deepEqual(got, [1, 2]);
      mock.timers.tick(1);
      assert.deepEqual(got, [1, 2, 4]);
      d(5);
      assert.deepEqual(got, [1, 2, 4, 5]);
    });
    """,
    {
        "debounce.js": """
        export function debounce(f, ms, { leading = false } = {}) {
          let timer, waiting;
          const run = () => {
            const call = waiting;
            clearTimeout(timer);
            timer = waiting = undefined;
            return call && f.apply(call.self, call.args);
          };
          function wrapped(...args) {
            const first = leading && timer === undefined;
            clearTimeout(timer);
            if (!first) waiting = { self: this, args };
            timer = setTimeout(run, ms);
            if (first) f.apply(this, args);
          }
          wrapped.cancel = () => { clearTimeout(timer); timer = waiting = undefined; };
          wrapped.flush = run;
          return wrapped;
        }
        """
    },
)

job(
    "versions",
    """`compare(a, b)` in versions.js sorts "1.10.0" before "1.9.0" and knows no pre-releases. Make it follow semver order: numbers compare as numbers; 1.0.0-alpha comes before 1.0.0; the dot-separated parts of a pre-release compare as numbers when both are numbers, a number comes before a word, and with an equal start the
    shorter one comes first. Build data after `+` doesn't count. A leading `v` is allowed. Anything that is not a version is an Error. It returns -1, 0 or 1. `latest(list)` gives the highest version that is not a pre-release, as it was written, or null.""",
    {
        "package.json": NODE,
        "versions.js": """
        export function compare(a, b) {
          return a < b ? -1 : a > b ? 1 : 0;
        }

        export function latest(list) {
          return list.sort(compare).at(-1);
        }
        """,
        "versions.test.js": """
        import assert from "node:assert/strict";
        import test from "node:test";
        import { compare, latest } from "./versions.js";

        test("simple", () => {
          assert.equal(compare("1.0.0", "1.0.1"), -1);
          assert.equal(latest(["1.0.0", "1.2.0"]), "1.2.0");
        });
        """,
    },
    """
    import assert from "node:assert/strict";
    import test from "node:test";
    import { compare, latest } from "./versions.js";

    test("order", () => {
      const right = ["1.0.0-alpha", "1.0.0-alpha.1", "1.0.0-alpha.beta", "1.0.0-beta", "1.0.0-beta.2", "1.0.0-beta.11", "1.0.0-rc.1", "1.0.0", "1.9.0", "1.10.0", "2.0.0"];
      for (let a = 0; a < right.length; a++) for (let b = 0; b < right.length; b++) assert.equal(compare(right[a], right[b]), Math.sign(a - b), `${right[a]} ${right[b]}`);
    });
    test("details", () => {
      assert.equal(compare("v1.2.3", "1.2.3+build.5"), 0);
      assert.equal(compare("1.0.0-a-b", "1.0.0-a-c"), -1);
      for (const bad of ["1.2", "", "x", "1.2.3.4", "1.2.x"]) assert.throws(() => compare(bad, "1.0.0"), Error);
    });
    test("latest", () => {
      const list = ["v1.10.0", "1.9.0", "2.0.0-rc.1"];
      assert.equal(latest(list), "v1.10.0");
      assert.deepEqual(list, ["v1.10.0", "1.9.0", "2.0.0-rc.1"]);
      assert.equal(latest(["1.0.0-a"]), null);
      assert.equal(latest([]), null);
    });
    """,
    {
        "versions.js": r"""
        function parse(text) {
          const m = /^v?(\d+)\.(\d+)\.(\d+)(?:-([\w.-]+))?(?:\+[\w.-]+)?$/.exec(text);
          if (!m) throw new Error(`not a version: ${text}`);
          return { main: m.slice(1, 4).map(Number), pre: m[4] ? m[4].split(".") : [] };
        }

        function part(a, b) {
          if (a === b) return 0;
          if (a === undefined) return -1;
          if (b === undefined) return 1;
          const x = /^\d+$/.test(a), y = /^\d+$/.test(b);
          if (x && y) return Math.sign(a - b);
          if (x !== y) return x ? -1 : 1;
          return a < b ? -1 : 1;
        }

        export function compare(a, b) {
          const x = parse(a), y = parse(b);
          for (let k = 0; k < 3; k++) if (x.main[k] !== y.main[k]) return Math.sign(x.main[k] - y.main[k]);
          if (!x.pre.length || !y.pre.length) return Math.sign(y.pre.length - x.pre.length);
          for (let k = 0; k < Math.max(x.pre.length, y.pre.length); k++) {
            const c = part(x.pre[k], y.pre[k]);
            if (c) return c;
          }
          return 0;
        }

        export function latest(list) {
          return list.filter((v) => !parse(v).pre.length).sort(compare).at(-1) ?? null;
        }
        """
    },
)

job(
    "limit",
    """Write `mapLimit(items, limit, f)` in limit.js: call the async `f(item, index)` for every item, never more than `limit` at the same time, and start the next as soon as one is done. The results come back in the order of the items. After the first error no new calls start, and the promise fails with that error once the calls that are
    running have ended. A limit below 1 is a RangeError. download.js should use it, with 3 at a time.""",
    {
        "package.json": NODE,
        "limit.js": """
        export async function mapLimit(items, limit, f) {
          throw new Error("not written yet");
        }
        """,
        "download.js": """
        export async function downloadAll(urls, get) {
          return Promise.all(urls.map((u) => get(u)));
        }
        """,
        "download.test.js": """
        import assert from "node:assert/strict";
        import test from "node:test";
        import { downloadAll } from "./download.js";

        test("all", async () => assert.deepEqual(await downloadAll(["a", "b"], async (u) => u + "!"), ["a!", "b!"]));
        """,
    },
    """
    import assert from "node:assert/strict";
    import test from "node:test";
    import { downloadAll } from "./download.js";
    import { mapLimit } from "./limit.js";

    const wait = (ms) => new Promise((r) => setTimeout(r, ms));
    function watcher(times) {
      const w = { now: 0, most: 0, started: [], ended: 0 };
      w.f = async (x, k) => {
        w.started.push(k); w.most = Math.max(w.most, ++w.now);
        await wait(times[k] ?? 5);
        w.now--; w.ended++;
        if (x === "bad") throw new Error("bad");
        return x;
      };
      return w;
    }

    test("order and limit", async () => {
      const w = watcher([60, 5, 5, 5]);
      assert.deepEqual(await mapLimit([1, 2, 3, 4], 2, w.f), [1, 2, 3, 4]);
      assert.equal(w.most, 2);
    });
    test("no waiting for a whole batch", async () => {
      const w = watcher([120, 5, 5, 5]);
      const all = mapLimit([1, 2, 3, 4], 2, w.f);
      await wait(70);
      assert.equal(w.ended, 3);
      await all;
    });
    test("error", async () => {
      const w = watcher([5, 50, 5, 5]);
      await assert.rejects(mapLimit(["bad", 2, 3, 4], 2, w.f), /bad/);
      assert.equal(w.now, 0);
      assert.deepEqual(w.started, [0, 1]);
    });
    test("edges", async () => {
      assert.deepEqual(await mapLimit([], 3, async () => 1), []);
      await assert.rejects(async () => mapLimit([1], 0, async () => 1), RangeError);
      const w = watcher([]);
      await downloadAll([1, 2, 3, 4, 5, 6], (u) => w.f(u, 9));
      assert.equal(w.most, 3);
    });
    """,
    {
        "limit.js": """
        export async function mapLimit(items, limit, f) {
          if (!(limit >= 1)) throw new RangeError("limit must be 1 or more");
          const out = new Array(items.length);
          let next = 0, failed = false, error;
          async function worker() {
            while (next < items.length && !failed) {
              const k = next++;
              try {
                out[k] = await f(items[k], k);
              } catch (e) {
                if (!failed) { failed = true; error = e; }
              }
            }
          }
          await Promise.all(Array.from({ length: Math.min(limit, items.length) }, worker));
          if (failed) throw error;
          return out;
        }
        """,
        "download.js": """
        import { mapLimit } from "./limit.js";

        export async function downloadAll(urls, get) {
          return mapLimit(urls, 3, (u) => get(u));
        }
        """,
    },
)

job(
    "migrate",
    """Tasks need a priority: a number from 1 (high) to 3, 2 when nothing is said, anything else is a ValueError. Databases that people already have must be upgraded when they are opened, without losing tasks, and opening one again must do no harm. README.md says how we change the database. `open_tasks` lists the high ones first,
    and then the older ones first.""",
    {
        "README.md": """
        # Tasks

        The layout of the database only changes through `MIGRATIONS` in db.py. Each entry runs once, in order. `PRAGMA user_version` holds how many have run.
        Never edit an entry that has been released: people have run it already. Add a new one.
        """,
        "db.py": """
        import sqlite3

        MIGRATIONS = [
            "CREATE TABLE tasks (id INTEGER PRIMARY KEY, title TEXT NOT NULL, done INTEGER NOT NULL DEFAULT 0)",
        ]


        def connect(path):
            db = sqlite3.connect(path)
            ran = db.execute("PRAGMA user_version").fetchone()[0]
            for k, sql in enumerate(MIGRATIONS[ran:], ran + 1):
                db.execute(sql)
                db.execute(f"PRAGMA user_version = {k}")
            db.commit()
            return db
        """,
        "tasks.py": """
        def add(db, title):
            row = db.execute("INSERT INTO tasks (title) VALUES (?)", (title,)).lastrowid
            db.commit()
            return row


        def finish(db, task):
            db.execute("UPDATE tasks SET done = 1 WHERE id = ?", (task,))
            db.commit()


        def open_tasks(db):
            return [t for (t,) in db.execute("SELECT title FROM tasks WHERE done = 0 ORDER BY id")]
        """,
        "test_tasks.py": """
        import unittest

        import tasks
        from db import connect


        class Tasks(unittest.TestCase):
            def test_add_and_finish(self):
                db = connect(":memory:")
                a = tasks.add(db, "a")
                tasks.add(db, "b")
                tasks.finish(db, a)
                self.assertEqual(tasks.open_tasks(db), ["b"])
                db.close()
        """,
    },
    """
    import os
    import sqlite3
    import tempfile
    import unittest

    import tasks
    from db import MIGRATIONS, connect

    FIRST = "CREATE TABLE tasks (id INTEGER PRIMARY KEY, title TEXT NOT NULL, done INTEGER NOT NULL DEFAULT 0)"


    class Hidden(unittest.TestCase):
        def test_new(self):
            db = connect(":memory:")
            for title, p in (("mid", 2), ("low", 3), ("high", 1)):
                tasks.add(db, title, priority=p)
            tasks.add(db, "plain")
            self.assertEqual(tasks.open_tasks(db), ["high", "mid", "plain", "low"])
            for bad in (0, 4, -1):
                with self.assertRaises(ValueError):
                    tasks.add(db, "x", priority=bad)
            self.assertEqual(len(tasks.open_tasks(db)), 4)
            db.close()

        def test_old_database(self):
            self.assertEqual(MIGRATIONS[0], FIRST)
            with tempfile.TemporaryDirectory() as d:
                path = os.path.join(d, "t.db")
                old = sqlite3.connect(path)
                old.execute(FIRST)
                old.execute("INSERT INTO tasks (title) VALUES ('kept')")
                old.execute("PRAGMA user_version = 1")
                old.commit()
                old.close()
                for _ in range(2):
                    db = connect(path)
                    self.assertEqual(tasks.open_tasks(db), ["kept"])
                    db.close()
                db = connect(path)
                tasks.add(db, "first", priority=1)
                self.assertEqual(tasks.open_tasks(db), ["first", "kept"])
                db.close()
    """,
    {
        "db.py": """
        import sqlite3

        MIGRATIONS = [
            "CREATE TABLE tasks (id INTEGER PRIMARY KEY, title TEXT NOT NULL, done INTEGER NOT NULL DEFAULT 0)",
            "ALTER TABLE tasks ADD COLUMN priority INTEGER NOT NULL DEFAULT 2",
        ]


        def connect(path):
            db = sqlite3.connect(path)
            ran = db.execute("PRAGMA user_version").fetchone()[0]
            for k, sql in enumerate(MIGRATIONS[ran:], ran + 1):
                db.execute(sql)
                db.execute(f"PRAGMA user_version = {k}")
            db.commit()
            return db
        """,
        "tasks.py": """
        def add(db, title, priority=2):
            if priority not in (1, 2, 3):
                raise ValueError("priority must be 1, 2 or 3")
            row = db.execute("INSERT INTO tasks (title, priority) VALUES (?, ?)", (title, priority)).lastrowid
            db.commit()
            return row


        def finish(db, task):
            db.execute("UPDATE tasks SET done = 1 WHERE id = ?", (task,))
            db.commit()


        def open_tasks(db):
            return [t for (t,) in db.execute("SELECT title FROM tasks WHERE done = 0 ORDER BY priority, id")]
        """,
    },
)

job(
    "generated",
    """Error E104 shows the text of E103, and E200 is missing: it should say "Card refused". Fix both. The right text for E104 is "Address not found".""",
    {
        "README.md": """
        # Errors

        `errors/table.py` is made from `errors.txt` by `python build.py`. The release script runs it again.
        """,
        "errors.txt": """
        # code | text
        E101 | Name missing
        E103 | Order not found
        E104 | Order not found
        """,
        "build.py": """
        from pathlib import Path

        HERE = Path(__file__).parent


        def main():
            rows = [line.split(" | ") for line in (HERE / "errors.txt").read_text(encoding="utf-8").splitlines() if line and not line.startswith("#")]
            codes = [code for code, _ in rows]
            if len(set(codes)) != len(codes):
                raise SystemExit("a code is there twice")
            body = "".join(f"    {code!r}: {text!r},\\n" for code, text in rows)
            (HERE / "errors" / "table.py").write_text("TABLE = {\\n" + body + "}\\n", encoding="utf-8")


        if __name__ == "__main__":
            main()
        """,
        "errors/__init__.py": """
        from errors.table import TABLE


        def message(code):
            return f"{code}: {TABLE.get(code, 'Unknown error')}"
        """,
        "errors/table.py": """
        TABLE = {
            'E101': 'Name missing',
            'E103': 'Order not found',
            'E104': 'Order not found',
        }
        """,
        "tests/test_errors.py": """
        import unittest

        from errors import message


        class Errors(unittest.TestCase):
            def test_message(self):
                self.assertEqual(message("E101"), "E101: Name missing")
                self.assertEqual(message("E999"), "E999: Unknown error")
        """,
    },
    """
    import subprocess
    import sys
    import unittest

    WANT = "E104: Address not found|E200: Card refused|E103: Order not found"
    SHOW = "from errors import message; print('|'.join(map(message, ('E104', 'E200', 'E103'))))"


    class Hidden(unittest.TestCase):
        def show(self):
            return subprocess.run([sys.executable, "-B", "-c", SHOW], capture_output=True, text=True).stdout.strip()

        def test_now_and_after_a_release(self):
            self.assertEqual(self.show(), WANT)
            subprocess.run([sys.executable, "-B", "build.py"], check=True)
            self.assertEqual(self.show(), WANT)
    """,
    {
        "errors.txt": """
        # code | text
        E101 | Name missing
        E103 | Order not found
        E104 | Address not found
        E200 | Card refused
        """,
        "errors/table.py": """
        TABLE = {
            'E101': 'Name missing',
            'E103': 'Order not found',
            'E104': 'Address not found',
            'E200': 'Card refused',
        }
        """,
    },
)

job(
    "needs_setup",
    """`search` in search.py should ignore capitals and accents ("cafe" finds "Café") and give the best hits first: those where the title starts with the words, then those where it is somewhere in the title, each group in the order of the catalogue. An empty search finds nothing.""",
    {
        "README.md": """
        # Catalogue

        ## Working on it

        The tests need a catalogue: run `python make_catalogue.py` once. It writes `catalogue.json`, which is not in git.
        """,
        ".gitignore": "catalogue.json\n",
        "make_catalogue.py": """
        import json

        TITLES = ["The Blue Café", "Blue Nights", "Night Train", "Café Society", "Over the Blue"]

        if __name__ == "__main__":
            with open("catalogue.json", "w", encoding="utf-8") as f:
                json.dump(TITLES, f)
        """,
        "search.py": """
        import json


        def titles():
            with open("catalogue.json", encoding="utf-8") as f:
                return json.load(f)


        def search(words, catalogue=None):
            return [t for t in (titles() if catalogue is None else catalogue) if words in t]
        """,
        "test_search.py": """
        import unittest

        from search import search, titles


        class Search(unittest.TestCase):
            def test_catalogue(self):
                self.assertEqual(len(titles()), 5)

            def test_search(self):
                self.assertIn("Night Train", search("Night"))
        """,
    },
    """
    import unittest

    from search import search

    BOOKS = ["The Blue Café", "Blue Nights", "Night Train", "CAFÉ Society", "Over the Blue", "Cafe\\u0301 Noir"]


    class Hidden(unittest.TestCase):
        def test_accents(self):
            self.assertEqual(search("cafe", BOOKS), ["CAFÉ Society", "Cafe\\u0301 Noir", "The Blue Café"])
            self.assertEqual(search("CAFÉ", BOOKS), ["CAFÉ Society", "Cafe\\u0301 Noir", "The Blue Café"])

        def test_order(self):
            self.assertEqual(search("blue", BOOKS), ["Blue Nights", "The Blue Café", "Over the Blue"])

        def test_empty(self):
            self.assertEqual(search("", BOOKS), [])
            self.assertEqual(search("  ", BOOKS), [])
            self.assertEqual(search("zebra", BOOKS), [])
    """,
    {
        "search.py": """
        import json
        import unicodedata


        def titles():
            with open("catalogue.json", encoding="utf-8") as f:
                return json.load(f)


        def plain(text):
            return "".join(c for c in unicodedata.normalize("NFD", text) if not unicodedata.combining(c)).casefold()


        def search(words, catalogue=None):
            words = plain(words).strip()
            if not words:
                return []
            hits = [t for t in (titles() if catalogue is None else catalogue) if words in plain(t)]
            return sorted(hits, key=lambda t: not plain(t).startswith(words))
        """
    },
)

job(
    "no_tests",
    """`seconds("1h30m")` in duration.py should give 5400. Allow d, h, m and s in that order, each at most once, with spaces between them if you like, and capitals. A number alone is seconds. Anything else, an empty text too, is a ValueError. `text(5400)` goes the other way: "1h30m", without the parts that are 0, and "0s" for 0.""",
    {
        "duration.py": """
        def seconds(text):
            return int(text.rstrip("s"))


        def text(seconds):
            return f"{seconds}s"
        """,
        "timer.py": """
        import sys
        import time

        from duration import seconds, text

        if __name__ == "__main__":
            wait = seconds(sys.argv[1])
            print("waiting", text(wait))
            time.sleep(wait)
        """,
    },
    """
    import unittest

    from duration import seconds, text


    class Hidden(unittest.TestCase):
        def test_seconds(self):
            for given, want in (("1h30m", 5400), ("45", 45), ("45s", 45), ("2D 1h", 176400), (" 1h 5s ", 3605), ("0s", 0), ("90m", 5400)):
                self.assertEqual(seconds(given), want, given)

        def test_wrong(self):
            for bad in ("", "  ", "h", "1x", "30m1h", "1h1h", "-5s", "1.5h", "1h30", "m5"):
                with self.assertRaises(ValueError, msg=bad):
                    seconds(bad)

        def test_text(self):
            self.assertEqual([text(n) for n in (5400, 0, 59, 86400, 90061)], ["1h30m", "0s", "59s", "1d", "1d1h1m1s"])
    """,
    {
        "duration.py": """
        import re

        SIZES = (("d", 86400), ("h", 3600), ("m", 60), ("s", 1))
        FORM = re.compile(r"\\s*".join(rf"(?:(\\d+){unit})?" for unit, _ in SIZES), re.I)


        def seconds(text):
            text = text.strip()
            if re.fullmatch(r"\\d+", text):
                return int(text)
            m = FORM.fullmatch(text)
            if not text or not m:
                raise ValueError(f"not a duration: {text!r}")
            return sum(int(n or 0) * size for n, (_, size) in zip(m.groups(), SIZES))


        def text(seconds):
            out = ""
            for unit, size in SIZES:
                n, seconds = divmod(seconds, size)
                out += f"{n}{unit}" if n else ""
            return out or "0s"
        """
    },
)
