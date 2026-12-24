package com.reelbrainsave.share;

import java.net.MalformedURLException;
import java.net.URL;
import java.util.ArrayList;
import java.util.LinkedHashSet;
import java.util.List;
import java.util.Set;
import java.util.regex.Matcher;
import java.util.regex.Pattern;

/** Pure link helpers; no Android imports so they can be unit-tested on the JVM. */
public final class LinkParser {
    private static final Pattern URL_PATTERN = Pattern.compile("https?://[^\\s<>\"']+");
    private static final String TRAILING_PUNCTUATION = ").,;:!?]}>";

    private LinkParser() {}

    /** Pulls unique http(s) links out of shared text (captions often surround the link). */
    public static List<String> extractUrls(String text) {
        if (text == null) {
            return new ArrayList<>();
        }
        Set<String> seen = new LinkedHashSet<>();
        Matcher matcher = URL_PATTERN.matcher(text);
        while (matcher.find()) {
            String url = stripTrailing(matcher.group());
            if (url.length() > "https://".length()) {
                seen.add(url);
            }
        }
        return new ArrayList<>(seen);
    }

    public static String stripTrailing(String url) {
        String clean = url;
        while (clean.length() > 0 && TRAILING_PUNCTUATION.indexOf(clean.charAt(clean.length() - 1)) >= 0) {
            clean = clean.substring(0, clean.length() - 1);
        }
        return clean;
    }

    /** Returns a trimmed server base URL without a trailing slash, or null when invalid. */
    public static String normalizeServerUrl(String raw) {
        if (raw == null) {
            return null;
        }
        String url = raw.trim();
        while (url.endsWith("/")) {
            url = url.substring(0, url.length() - 1);
        }
        if (!url.startsWith("http://") && !url.startsWith("https://")) {
            return null;
        }
        try {
            URL parsed = new URL(url);
            if (parsed.getHost() == null || parsed.getHost().isEmpty()) {
                return null;
            }
        } catch (MalformedURLException exc) {
            return null;
        }
        return url;
    }
}
