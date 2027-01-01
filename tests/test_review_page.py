"""Tests for catalog lookup and review-page fetch/verify."""

from __future__ import annotations

import json
import unittest
from unittest.mock import patch

from bookclub import review_page


class TestTitleMatch(unittest.TestCase):
    def test_substring_and_tokens(self):
        self.assertTrue(
            review_page.page_mentions_title(
                "War and Peace is a novel by Leo Tolstoy.", "War and Peace"
            )
        )
        self.assertFalse(
            review_page.page_mentions_title(
                "Anna Karenina is a novel by Leo Tolstoy.", "War and Peace"
            )
        )

    def test_html_to_text_strips_tags(self):
        text = review_page.html_to_text(
            "<html><script>ignore</script><p>War and Peace</p><br>1225 pages</html>"
        )
        self.assertIn("War and Peace", text)
        self.assertIn("1225 pages", text)
        self.assertNotIn("ignore", text)
        self.assertNotIn("<p>", text)


class TestParsePageCountFromCatalogText(unittest.TestCase):
    def test_litres_obem_stranits(self):
        snippet = "Иметь или быть? Объем 270 страниц 1976 год"
        self.assertEqual(review_page.parse_page_count_from_catalog_text(snippet), 270)

    def test_litres_obyom_yo_and_kreutzer_snippet(self):
        snippet = "Крейцерова соната Объём 120 страниц 1891 год"
        self.assertEqual(review_page.parse_page_count_from_catalog_text(snippet), 120)

    def test_english_pages(self):
        self.assertEqual(
            review_page.parse_page_count_from_catalog_text(
                "War and Peace is a novel. 1225 pages."
            ),
            1225,
        )

    def test_goodreads_comma_separated_pages(self):
        self.assertEqual(
            review_page.parse_page_count_from_catalog_text("Print length 1,225 pages"),
            1225,
        )

    def test_goodreads_paperback_snippet(self):
        self.assertEqual(
            review_page.parse_page_count_from_catalog_text(
                "The Count of Monte Cristo Paperback, 296 pages — Alexandre Dumas"
            ),
            296,
        )

    def test_goodreads_json_ld_number_of_pages(self):
        html = (
            '<script type="application/ld+json">'
            '{"@type":"Book","name":"Example","numberOfPages":1278}'
            "</script>"
        )
        self.assertEqual(review_page.parse_page_count_from_review_html(html), 1278)

    def test_fetch_review_page_returns_json_ld_separately(self):
        body = (
            '<html><head><script type="application/ld+json">'
            '{"@type":"Book","numberOfPages":440}'
            "</script></head><body><p>Goodreads book page</p></body></html>"
        )
        with patch.object(
            review_page,
            "http_get",
            return_value=("https://www.goodreads.com/book/show/1/", body),
        ):
            got = review_page.fetch_review_page(
                "https://www.goodreads.com/book/show/1/"
            )
        self.assertIsNotNone(got)
        assert got is not None
        _final, text, json_pages = got
        self.assertEqual(json_pages, 440)
        self.assertNotIn("440 pages", text)

    def test_russian_str_short(self):
        self.assertEqual(
            review_page.parse_page_count_from_catalog_text("книга, 320 стр."), 320
        )

    def test_german_seiten(self):
        self.assertEqual(
            review_page.parse_page_count_from_catalog_text("Der Prozess, 251 Seiten."),
            251,
        )

    def test_rejects_too_small_or_large(self):
        self.assertIsNone(review_page.parse_page_count_from_catalog_text("3 pages"))
        self.assertIsNone(review_page.parse_page_count_from_catalog_text("60000 pages"))

    def test_plain_pages_up_to_five_digits(self):
        self.assertEqual(
            review_page.parse_page_count_from_catalog_text("Edition, 12000 pages"),
            12000,
        )

    def test_comma_grouped_pages_not_short_suffix(self):
        self.assertEqual(
            review_page.parse_page_count_from_catalog_text("Print length 1,225 pages"),
            1225,
        )

    def test_space_thousands_separator_pages(self):
        self.assertEqual(
            review_page.parse_page_count_from_catalog_text(
                "Print length 1\u00a0225 pages"
            ),
            1225,
        )

    def test_str_abbreviation_not_stroka_prefix(self):
        self.assertIsNone(
            review_page.parse_page_count_from_catalog_text("книга на 12000 строк")
        )
        self.assertEqual(
            review_page.parse_page_count_from_catalog_text("книга, 320 стр."),
            320,
        )

    def test_fetch_review_page_film_prefers_runtime_over_book_pages(self):
        body = (
            "<html><body>Feature film. Runtime 142 min. "
            "Based on a novel, 320 pages.</body></html>"
        )
        with patch.object(review_page, "http_get", return_value=("https://imdb.com/title/1/", body)):
            got = review_page.fetch_review_page(
                "https://www.imdb.com/title/tt1/", entity="film"
            )
        self.assertIsNotNone(got)
        assert got is not None
        _final, _text, count = got
        self.assertEqual(count, 142)

    def test_film_runtime_minutes(self):
        self.assertEqual(
            review_page.parse_page_count_from_catalog_text(
                "Runtime 142 min", entity="film"
            ),
            142,
        )
        self.assertEqual(
            review_page.parse_page_count_from_catalog_text(
                "Runtime 9 min", entity="film"
            ),
            9,
        )
        self.assertIsNone(
            review_page.parse_page_count_from_catalog_text(
                "Runtime 142 min", entity="book"
            )
        )

    def test_pages_not_parsed_from_long_digit_run(self):
        self.assertIsNone(
            review_page.parse_page_count_from_catalog_text(
                "id 12345678901234567890 pages"
            )
        )

    def test_pages_after_long_digit_run(self):
        noise = "9" * 80
        self.assertEqual(
            review_page.parse_page_count_from_catalog_text(
                f"catalog {noise} Объём 120 страниц"
            ),
            120,
        )

    def test_pages_beyond_page_text_limit_window_in_full_plain(self):
        tail = " War and Peace. 1225 pages."
        pad = "x" * (review_page.PAGE_TEXT_LIMIT + 500)
        plain = pad + tail
        self.assertEqual(
            review_page.parse_page_count_from_catalog_text(plain),
            1225,
        )
        self.assertGreater(len(plain), review_page.PAGE_TEXT_LIMIT)

    def test_llm_value_not_parser_job_here(self):
        self.assertIsNone(review_page.parse_page_count_from_catalog_text(""))


class TestHostAllowlist(unittest.TestCase):
    def test_allows_wikipedia_and_rejects_localhost(self):
        self.assertTrue(
            review_page.host_allowed("https://en.wikipedia.org/wiki/War_and_Peace")
        )
        self.assertTrue(
            review_page.host_allowed("https://api.litres.ru/foundation/api/search")
        )
        self.assertTrue(
            review_page.host_allowed("https://v3.sg.media-imdb.com/suggestion/x/x.json")
        )
        self.assertTrue(review_page.host_allowed("https://www.wikidata.org/w/api.php"))
        self.assertTrue(review_page.host_allowed("https://www.kinopoisk.ru/film/1/"))
        self.assertFalse(review_page.host_allowed("https://127.0.0.1/secret"))
        self.assertFalse(review_page.host_allowed("http://localhost/wiki"))
        self.assertFalse(
            review_page.host_allowed("https://en.wikipedia.org.evil.example/wiki")
        )


class TestRussianCatalogPreference(unittest.TestCase):
    def test_cyrillic_title_or_russian_ui(self):
        self.assertTrue(review_page.prefers_russian_catalog("Война и мир", "en"))
        self.assertTrue(review_page.prefers_russian_catalog("War and Peace", "ru"))
        self.assertFalse(review_page.prefers_russian_catalog("War and Peace", "en"))
        self.assertFalse(review_page.prefers_russian_catalog("Der Prozess", "de"))


class TestCatalogLookup(unittest.TestCase):
    def test_wikipedia_opensearch_match(self):
        payload = json.dumps(
            [
                "War and Peace",
                ["War and Peace"],
                ["novel by Leo Tolstoy"],
                ["https://en.wikipedia.org/wiki/War_and_Peace"],
            ]
        )

        def fake_get(url: str, **_kwargs: object) -> tuple[str, str] | None:
            if "wikipedia.org" in url:
                return url, payload
            return None

        with patch.object(review_page, "http_get", side_effect=fake_get):
            url = review_page.pick_catalog_review_url(
                "War and Peace", lang="en", entity="book"
            )
        self.assertEqual(url, "https://en.wikipedia.org/wiki/War_and_Peace")

    def test_russian_book_prefers_litres(self):
        litres = {
            "payload": {
                "data": [
                    {
                        "instance": {
                            "title": "Война и Мир. Том 1-2",
                            "url": "/book/lev-tolstoy/voyna-i-mir-tom-1-2-1/",
                        }
                    },
                    {
                        "instance": {
                            "title": "Война и мир",
                            "url": "/book/lev-tolstoy/voyna-i-mir-2/",
                        }
                    },
                ]
            }
        }
        goodreads = [
            {
                "bookTitleBare": "War and Peace",
                "bookUrl": "/book/show/656.War_and_Peace",
            }
        ]

        def fake_get(url: str, **_kwargs: object) -> tuple[str, str] | None:
            if "api.litres.ru" in url:
                return url, json.dumps(litres)
            if "goodreads.com" in url:
                return url, json.dumps(goodreads)
            return None

        with patch.object(review_page, "http_get", side_effect=fake_get):
            url = review_page.pick_catalog_review_url(
                "Война и мир", lang="en", entity="book"
            )
        self.assertEqual(url, "https://www.litres.ru/book/lev-tolstoy/voyna-i-mir-2/")

    def test_non_russian_book_prefers_goodreads(self):
        litres = {
            "payload": {
                "data": [
                    {
                        "instance": {
                            "title": "War and Peace",
                            "url": "/book/lev-tolstoy/voyna-i-mir-2/",
                        }
                    }
                ]
            }
        }
        goodreads = [
            {
                "bookTitleBare": "War and Peace",
                "bookUrl": "/book/show/656.War_and_Peace",
            }
        ]

        def fake_get(url: str, **_kwargs: object) -> tuple[str, str] | None:
            if "goodreads.com" in url:
                return url, json.dumps(goodreads)
            if "api.litres.ru" in url:
                return url, json.dumps(litres)
            return None

        with patch.object(review_page, "http_get", side_effect=fake_get):
            url = review_page.pick_catalog_review_url(
                "War and Peace", lang="en", entity="book"
            )
        self.assertEqual(url, "https://www.goodreads.com/book/show/656.War_and_Peace")

    def test_russian_ui_language_prefers_litres_for_latin_title(self):
        litres = {
            "payload": {
                "data": [
                    {
                        "instance": {
                            "title": "War and Peace",
                            "url": "/book/lev-tolstoy/voyna-i-mir-2/",
                        }
                    }
                ]
            }
        }

        def fake_get(url: str, **_kwargs: object) -> tuple[str, str] | None:
            if "api.litres.ru" in url:
                return url, json.dumps(litres)
            if "goodreads.com" in url:
                self.fail("Goodreads should not be queried first for lang=ru")
            return None

        with patch.object(review_page, "http_get", side_effect=fake_get):
            url = review_page.pick_catalog_review_url(
                "War and Peace", lang="ru", entity="book"
            )
        self.assertEqual(url, "https://www.litres.ru/book/lev-tolstoy/voyna-i-mir-2/")

    def test_russian_film_prefers_kinopoisk(self):
        wikidata_search = {
            "search": [{"id": "Q123", "label": "Брат", "description": "1997 film"}]
        }
        wikidata_entities = {
            "entities": {
                "Q123": {
                    "labels": {"ru": {"value": "Брат"}},
                    "claims": {
                        "P2605": [
                            {
                                "mainsnak": {
                                    "datavalue": {"value": "41519", "type": "string"}
                                }
                            }
                        ],
                        "P345": [
                            {
                                "mainsnak": {
                                    "datavalue": {
                                        "value": "tt0118767",
                                        "type": "string",
                                    }
                                }
                            }
                        ],
                    },
                }
            }
        }
        imdb = {
            "d": [{"id": "tt0118767", "l": "Brat", "qid": "movie"}],
        }

        def fake_get(url: str, **_kwargs: object) -> tuple[str, str] | None:
            if "wbsearchentities" in url:
                return url, json.dumps(wikidata_search)
            if "wbgetentities" in url:
                return url, json.dumps(wikidata_entities)
            if "media-imdb.com" in url:
                return url, json.dumps(imdb)
            return None

        with patch.object(review_page, "http_get", side_effect=fake_get):
            url = review_page.pick_catalog_review_url("Брат", lang="en", entity="film")
        self.assertEqual(url, "https://www.kinopoisk.ru/film/41519/")

    def test_non_russian_film_prefers_imdb(self):
        imdb = {
            "d": [
                {"id": "tt1375666", "l": "Inception: The Cobol Job", "qid": "video"},
                {"id": "tt1375666", "l": "Inception", "qid": "movie"},
            ]
        }
        wikidata_search = {"search": [{"id": "Q25188", "label": "Inception"}]}
        wikidata_entities = {
            "entities": {
                "Q25188": {
                    "labels": {"en": {"value": "Inception"}},
                    "claims": {
                        "P2605": [
                            {
                                "mainsnak": {
                                    "datavalue": {"value": "447301", "type": "string"}
                                }
                            }
                        ]
                    },
                }
            }
        }

        def fake_get(url: str, **_kwargs: object) -> tuple[str, str] | None:
            if "media-imdb.com" in url:
                return url, json.dumps(imdb)
            if "wikidata.org" in url:
                return url, json.dumps(
                    wikidata_search if "wbsearchentities" in url else wikidata_entities
                )
            return None

        with patch.object(review_page, "http_get", side_effect=fake_get):
            url = review_page.pick_catalog_review_url(
                "Inception", lang="en", entity="film"
            )
        self.assertEqual(url, "https://www.imdb.com/title/tt1375666/")

    def test_skips_disambiguation(self):
        payload = json.dumps(
            [
                "Dune",
                ["Dune (disambiguation)"],
                ["Dune may refer to"],
                ["https://en.wikipedia.org/wiki/Dune_(disambiguation)"],
            ]
        )
        with patch.object(review_page, "http_get", return_value=("https://x", payload)):
            url = review_page.pick_catalog_review_url("Dune", lang="en", entity="film")
        self.assertIsNone(url)

    def test_verified_url_requires_title_on_page(self):
        def fake_fetch(url: str) -> tuple[str, str] | None:
            if "wrong-id" in url:
                return url, "Some other book entirely. 12 pages."
            return url, "War and Peace is a novel. 1225 pages."

        with patch.object(review_page, "fetch_review_text", side_effect=fake_fetch):
            chosen = review_page.first_verified_review_url(
                [
                    "https://www.goodreads.com/book/show/1.wrong-id",
                    "https://en.wikipedia.org/wiki/War_and_Peace",
                ],
                "War and Peace",
            )
        self.assertEqual(chosen, "https://en.wikipedia.org/wiki/War_and_Peace")


class TestSameTitleChoices(unittest.TestCase):
    def test_exact_title_beats_a_longer_higher_rated_variant(self):
        hits = [
            review_page.CatalogHit(
                url="https://www.litres.ru/book/long/",
                title="Война и мир. Том 1",
                review_count=5000,
            ),
            review_page.CatalogHit(
                url="https://www.litres.ru/book/exact/",
                title="Война и мир",
                review_count=3,
            ),
        ]
        chosen = review_page._same_title_choices(hits, "Война и мир")
        self.assertEqual(
            [hit.url for hit in chosen], ["https://www.litres.ru/book/exact/"]
        )

    def test_litres_same_title_ranked_by_ratings(self):
        litres = {
            "payload": {
                "data": [
                    {
                        "instance": {
                            "title": "Мастер и Маргарита",
                            "url": "/book/quiet/",
                            "rating": {"rated_total_count": 18},
                            "persons": [
                                {"full_name": "Михаил Булгаков", "role": "author"},
                                {"full_name": "Литрес Классика", "role": "publisher"},
                            ],
                        }
                    },
                    {
                        "instance": {
                            "title": "Мастер и Маргарита",
                            "url": "/book/popular/",
                            "rating": {"rated_total_count": 3127},
                            "persons": [
                                {"full_name": "Михаил Булгаков", "role": "author"}
                            ],
                            "subtitle": "Иллюстрированное издание",
                        }
                    },
                    {
                        "instance": {
                            "title": "Мастер и Маргарита. Графический роман",
                            "url": "/book/graphic/",
                            "rating": {"rated_total_count": 99999},
                        }
                    },
                ]
            }
        }

        def fake_get(url: str, **_kwargs: object) -> tuple[str, str] | None:
            if "api.litres.ru" in url:
                return url, json.dumps(litres)
            return None

        with patch.object(review_page, "http_get", side_effect=fake_get):
            options = review_page.catalog_review_options(
                "Мастер и Маргарита", lang="ru", entity="book"
            )
        self.assertEqual(
            [hit.url for hit in options],
            [
                "https://www.litres.ru/book/popular/",
                "https://www.litres.ru/book/quiet/",
            ],
        )
        self.assertEqual(options[0].review_count, 3127)
        self.assertEqual(options[0].author, "Михаил Булгаков")
        self.assertEqual(options[0].detail, "Иллюстрированное издание")
        self.assertEqual(options[1].author, "Михаил Булгаков")

    def test_goodreads_same_title_ranked_by_ratings(self):
        goodreads = [
            {
                "bookTitleBare": "Dune",
                "bookUrl": "/book/show/1.Dune_quiet",
                "ratingsCount": 10,
                "author": {"name": "Frank Herbert"},
            },
            {
                "bookTitleBare": "Dune",
                "bookUrl": "/book/show/2.Dune_popular",
                "ratingsCount": 9000,
                "author": {"name": "Frank Herbert"},
            },
            {
                "bookTitleBare": "Dune Messiah",
                "bookUrl": "/book/show/3.Dune_Messiah",
                "ratingsCount": 50,
                "author": {"name": "Frank Herbert"},
            },
        ]

        def fake_get(url: str, **_kwargs: object) -> tuple[str, str] | None:
            if "goodreads.com" in url:
                return url, json.dumps(goodreads)
            return None

        with patch.object(review_page, "http_get", side_effect=fake_get):
            options = review_page.catalog_review_options(
                "Dune", lang="en", entity="book"
            )
        self.assertEqual(
            [hit.url for hit in options],
            [
                "https://www.goodreads.com/book/show/2.Dune_popular",
                "https://www.goodreads.com/book/show/1.Dune_quiet",
            ],
        )

    def test_imdb_same_title_offers_each_year(self):
        imdb = {
            "d": [
                {
                    "id": "tt1160419",
                    "l": "Dune",
                    "qid": "movie",
                    "y": 2021,
                    "s": "Timothée Chalamet",
                },
                {"id": "tt0087182", "l": "Dune", "qid": "movie", "y": 1984},
                {"id": "tt15239678", "l": "Dune: Part Two", "qid": "movie", "y": 2024},
            ]
        }

        def fake_get(url: str, **_kwargs: object) -> tuple[str, str] | None:
            if "media-imdb.com" in url:
                return url, json.dumps(imdb)
            return None

        with patch.object(review_page, "http_get", side_effect=fake_get):
            options = review_page.catalog_review_options(
                "Dune", lang="en", entity="film"
            )
        self.assertEqual(
            [hit.url for hit in options],
            [
                "https://www.imdb.com/title/tt1160419/",
                "https://www.imdb.com/title/tt0087182/",
            ],
        )
        self.assertEqual(options[0].detail, "2021")
        self.assertEqual(options[1].detail, "1984")
