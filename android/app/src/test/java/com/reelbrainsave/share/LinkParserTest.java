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
