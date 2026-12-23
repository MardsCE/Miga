import unittest

from search_stack.related import DOUBTFUL, closest


def of(query, title, content="", url="https://site.example/a"):
    return closest(query, [{"title": title, "content": content, "url": url}])


class Related(unittest.TestCase):
    def test_what_was_asked_and_what_was_not(self):
        q = "Who received the IEEE Frank Rosenblatt Award"
        self.assertGreaterEqual(of(q, "IEEE Frank Rosenblatt Award", "Recipients"), 0.6)
        self.assertLess(of(q, "RECEIVED definition", "past tense of receive"), DOUBTFUL)
        self.assertEqual(closest(q, []), 0)

    def test_other_ways_of_writing_the_same_word(self):
        for q, title in (("Café Zoë", "CAFE ZOE"), ("recipients list", "The recipient lists"), ("población ciudades", "Poblacion de cada ciudad"),
                         ("москва музеи", "Музей в Москве")):
            self.assertGreaterEqual(of(q, title), 0.5, q)
        self.assertEqual(of("harbour tides", "x", url="https://a.example/harbour-tides_2025"), 1)
        self.assertEqual(of("ten", "often written"), 0)       # only from the start of a word

    def test_languages_without_spaces_or_with_short_words(self):
        q = "中国 IMO 女选手 初中生 名单"
        self.assertGreater(of(q, "历届IMO中国获奖女选手完整名单"), 0.5)
        self.assertEqual(of(q, "Adobe Account", "Manage your profile"), 0)
        self.assertGreater(of("서울 지하철 요금", "서울의 지하철 요금은 얼마인가"), 0.9)
        self.assertGreater(of("giá vé tàu Hà Nội", "Bảng giá vé tàu Hà Nội 2026"), 0.9)
        self.assertLess(of("giá vé tàu Hà Nội", "Weather today in Lisbon"), 0.1)

    def test_operators_are_not_words(self):
        self.assertEqual(of('site:en.wikipedia.org "Rosenblatt" OR perceptron -film', "Rosenblatt and the perceptron"), 1)
        self.assertEqual(of("site:example.org", "anything"), 1)     # nothing to compare: no reason to doubt


if __name__ == "__main__":
    unittest.main()
