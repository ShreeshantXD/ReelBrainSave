package com.reelbrainsave.share;

import static org.junit.Assert.assertEquals;
import static org.junit.Assert.assertNull;
import static org.junit.Assert.assertTrue;

import org.junit.Test;

import java.util.Arrays;
import java.util.Collections;

public class LinkParserTest {
    @Test
    public void extractsLinkFromCaptionAndStripsPunctuation() {
        String shared = "Check this out https://www.instagram.com/reel/AbC123/?igsh=xyz).";
        assertEquals(
                Collections.singletonList("https://www.instagram.com/reel/AbC123/?igsh=xyz"),
                LinkParser.extractUrls(shared));
    }

    @Test
    public void extractsMultipleUniqueLinksInOrder() {
        String shared = "https://www.instagram.com/p/one/ and https://www.instagram.com/reel/two/ "
                + "again https://www.instagram.com/p/one/";
        assertEquals(
                Arrays.asList("https://www.instagram.com/p/one/", "https://www.instagram.com/reel/two/"),
                LinkParser.extractUrls(shared));
    }

    @Test
    public void ignoresTextWithoutLinks() {
        assertTrue(LinkParser.extractUrls("just a caption, no url here").isEmpty());
        assertTrue(LinkParser.extractUrls("").isEmpty());
        assertTrue(LinkParser.extractUrls(null).isEmpty());
    }

    /** Starts with the cases of test_normalize_url in tests/test_core.py. */
    @Test
    public void normalizesReelUrlLikeTheLaptop() {
        String[][] cases = {
            {"https://www.instagram.com/reel/ABC123/?igsh=xyz&utm_source=ig#frag", "https://www.instagram.com/reel/ABC123"},
            {"HTTPS://WWW.Instagram.com/p/XYZ/", "https://www.instagram.com/p/XYZ"},
            {"https://example.com/watch?v=1&utm_medium=x&gclid=z", "https://example.com/watch?v=1"},
            {"https://example.com/", "https://example.com/"},
            {"https://example.com?q=a%20b*~&empty&bad=%", "https://example.com/?q=a+b%2A~&empty=&bad=%"},
        };
        for (String[] pair : cases) {
            assertEquals(pair[1], LinkParser.normalizeUrl(pair[0]));
        }
    }

    @Test
    public void parsesConnectionCodeOrLaptopAddress() {
        Server cloud = Server.parse(" reelbrainsave:https://x.supabase.co/|anon\n|phone ");
        assertTrue(cloud.cloud);
        assertEquals("https://x.supabase.co", cloud.base);
        assertEquals("reelbrainsave:https://x.supabase.co|anon|phone", cloud.encode());
        assertEquals(cloud.encode(), Server.parse(cloud.encode()).encode());
        assertEquals("http://192.168.1.20:8765", Server.parse("http://192.168.1.20:8765/").encode());
        assertNull(Server.parse("reelbrainsave:http://x.supabase.co|anon|phone"));
        assertNull(Server.parse("reelbrainsave:https://x.supabase.co|anon"));
        assertNull(Server.parse(""));
        assertNull(Server.parse(null));
    }

    @Test
    public void normalizesServerUrl() {
        assertEquals("http://192.168.1.20:8765", LinkParser.normalizeServerUrl("  http://192.168.1.20:8765///  "));
        assertEquals("https://laptop.tailnet.ts.net", LinkParser.normalizeServerUrl("https://laptop.tailnet.ts.net/"));
        assertNull(LinkParser.normalizeServerUrl(""));
        assertNull(LinkParser.normalizeServerUrl("192.168.1.20:8765"));
        assertNull(LinkParser.normalizeServerUrl("ftp://192.168.1.20"));
        assertNull(LinkParser.normalizeServerUrl(null));
    }
}
