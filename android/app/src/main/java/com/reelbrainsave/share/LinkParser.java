package com.reelbrainsave.share;

import java.io.UnsupportedEncodingException;
import java.net.MalformedURLException;
import java.net.URL;
import java.net.URLDecoder;
import java.net.URLEncoder;
import java.util.ArrayList;
import java.util.Arrays;
import java.util.LinkedHashSet;
import java.util.List;
import java.util.Locale;
import java.util.Set;
import java.util.regex.Matcher;
import java.util.regex.Pattern;

/** Pure link helpers; no Android imports so they can be unit-tested on the JVM. */
public final class LinkParser {
    private static final Pattern URL_PATTERN = Pattern.compile("https?://[^\\s<>\"']+");
    private static final Pattern URL_PARTS =
            Pattern.compile("(https?)://([^/?#]+)([^?#]*)(?:\\?([^#]*))?(?:#.*)?", Pattern.CASE_INSENSITIVE);
    private static final List<String> TRACKING_PARAMS = Arrays.asList("igsh", "si", "fbclid", "gclid");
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

    /** Mirrors normalize_url() in app/media.py so the same reel always gets the same URL. */
    public static String normalizeUrl(String raw) {
        Matcher parts = URL_PARTS.matcher(raw.trim());
        if (!parts.matches()) {
            return raw.trim();
        }
        String path = parts.group(3);
        int params = path.indexOf(';', path.lastIndexOf('/') + 1);
        if (params >= 0) {
            path = path.substring(0, params);
        }
        while (path.endsWith("/")) {
            path = path.substring(0, path.length() - 1);
        }
        StringBuilder query = new StringBuilder();
        for (String pair : (parts.group(4) == null ? "" : parts.group(4)).split("&")) {
            int equals = pair.indexOf('=');
            String key = recode(equals < 0 ? pair : pair.substring(0, equals));
            String lower = key.toLowerCase(Locale.ROOT);
            if (pair.isEmpty() || lower.startsWith("utm_") || TRACKING_PARAMS.contains(lower)) {
                continue;
            }
            query.append(query.length() == 0 ? "?" : "&").append(key).append('=')
                    .append(equals < 0 ? "" : recode(pair.substring(equals + 1)));
        }
        return parts.group(1).toLowerCase(Locale.ROOT) + "://" + parts.group(2).toLowerCase(Locale.ROOT)
                + (path.isEmpty() ? "/" : path) + query;
    }

    private static String recode(String value) {
        try {
            return URLEncoder.encode(URLDecoder.decode(value, "UTF-8"), "UTF-8").replace("*", "%2A").replace("%7E", "~");
        } catch (IllegalArgumentException | UnsupportedEncodingException exc) {
            return value; // a stray % sign: keep it as shared
        }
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
