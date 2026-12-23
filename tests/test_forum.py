import unittest

from search_stack.extract import extract

LONG = "The engine runs for ten minutes and then dies, whatever the weather is, and the fuel is new. " * 4


def read(body, url="https://boats.example/threads/engine.123/"):
    return extract(f"<html><head><title>Engine stalls</title></head><body>{body}</body></html>".encode(), "text/html", url)["text"]


def message(n, who, text, shell="article class='message' id='js-post-{}'"):
    shell = shell.format(n)
    return (f"<{shell}><div class='message-userDetails'><h4 class='username'>{who}</h4><span>Joined 2009</span></div><div class='message-body'>"
            f"<div class='bbWrapper'>{text}</div></div><div class='reactionsBar'>7 people liked this message</div></{shell.split()[0]}>")


THREAD = "<h1>Engine stalls</h1>" + message(1, "marlow", LONG) + message(2, "tess", "Open the tank vent two turns.") + message(3, "pike", "Or replace the pump, part <b>6E5-24410</b>.")


class Forum(unittest.TestCase):
    def test_every_message_arrives_with_its_author_and_in_order(self):
        t = read(THREAD)
        places = [t.index(x) for x in ("marlow", "ten minutes", "tess", "two turns", "pike", "6E5-24410")]
        self.assertEqual(places, sorted(places))
        for x in ("Joined 2009", "liked this"):
            self.assertNotIn(x, t)
        self.assertEqual(t.count("Open the tank vent"), 1)

    def test_any_sign_of_a_forum_will_do(self):
        plain = "https://boats.example/engine"
        for head in ("<meta name='generator' content='vBulletin 4.2'>", "<script type='application/ld+json'>{\"@type\": \"DiscussionForumPosting\"}</script>"):
            self.assertIn("6E5-24410", read(head + THREAD, plain), head)
        for url in ("https://forum.boats.example/x", "https://boats.example/viewtopic.php?t=9", "https://boats.example/questions/12/engine", "https://boats.example/forum"):
            self.assertIn("6E5-24410", read(THREAD, url), url)

    def test_messages_without_a_number_are_found_by_their_name(self):
        t = read("<h1>Engine stalls</h1>" + "".join(f"<div class='comment'><b class='author'>u{i}</b><p>Reply number {i} of this thread.</p></div>" for i in range(4)))
        for i in range(4):
            self.assertIn(f"Reply number {i}", t)

    def test_what_is_not_in_the_messages_is_kept(self):
        t = read(f"<article><h1>Engine stalls</h1><p>{LONG}</p><p>The opening text has the serial 88-1204.</p></article>"
                 + message(2, "tess", "Open the tank vent two turns.") + message(3, "pike", "Or replace the pump, part 6E5-24410."))
        for x in ("serial 88-1204", "two turns", "6E5-24410"):
            self.assertIn(x, t)

    def test_comments_under_an_article_stay_out(self):
        t = read(f"<article id='post-77'><h1>A walk</h1><p>{LONG}</p><p>{LONG}</p></article><section class='comments'>"
                 + "".join(message(i, f"u{i}", "Nice pictures, thank you!", "div class='comment' id='comment-{}'") for i in range(9)) + "</section>",
                 "https://walks.example/2025/03/a-walk/")
        self.assertIn("ten minutes", t)
        self.assertNotIn("Nice pictures", t)


if __name__ == "__main__":
    unittest.main()
