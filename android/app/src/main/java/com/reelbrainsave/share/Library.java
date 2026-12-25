package com.reelbrainsave.share;

import android.app.Activity;

import org.json.JSONArray;
import org.json.JSONException;
import org.json.JSONObject;

import java.io.IOException;
import java.io.UnsupportedEncodingException;
import java.net.URLEncoder;
import java.util.ArrayList;
import java.util.List;
import java.util.concurrent.Callable;
import java.util.concurrent.ExecutorService;
import java.util.concurrent.Executors;
import java.util.function.Consumer;

/** Reads notes from Supabase or the laptop; both return the same reel fields. */
final class Library {
    static final ExecutorService POOL = Executors.newFixedThreadPool(4);
    private static final String LIST_FIELDS =
            "id,url,status,error,title,source_title,summary,category,subcategory,tags,created_at,media_key";
    private static final String DETAIL_FIELDS = LIST_FIELDS
            + ",creator,duration,key_points,action_items,transcript,frames";

    private Library() {}

    /** Runs work off the main thread and reports back only while the screen is alive. */
    static <T> void load(Activity activity, Callable<T> work, Consumer<T> onResult, Consumer<String> onError) {
        POOL.execute(() -> {
            T result = null;
            String error = null;
            try {
                result = work.call();
            } catch (Exception exc) {
                error = SyncEngine.friendlyError(exc);
            }
            final T value = result;
            final String message = error;
            activity.runOnUiThread(() -> {
                if (activity.isFinishing() || activity.isDestroyed()) {
                    return;
                }
                if (message == null) {
                    onResult.accept(value);
                } else {
                    onError.accept(message);
                }
            });
        });
    }

    static List<JSONObject> list(Server server, String category, String query) throws IOException, JSONException {
        String path = server.cloud
                ? "/rest/v1/reels?select=" + LIST_FIELDS + "&order=created_at.desc,id.desc&limit=300"
                : "/api/reels?limit=300";
        if (!category.isEmpty()) {
            path += "&category=" + (server.cloud ? "eq." : "") + encode(category);
        }
        if (!query.isEmpty()) {
            path += server.cloud ? "&search_text=ilike." + encode("*" + query + "*") : "&q=" + encode(query);
        }
        String body = fetch(server, path, null);
        JSONArray rows = server.cloud ? new JSONArray(body) : new JSONObject(body).getJSONArray("reels");
        List<JSONObject> reels = new ArrayList<>();
        for (int i = 0; i < rows.length(); i++) {
            reels.add(rows.getJSONObject(i));
        }
        return reels;
    }

    static List<String> categories(Server server) throws IOException, JSONException {
        String body = fetch(server, server.cloud ? "/rest/v1/reel_categories?select=category" : "/api/categories", null);
        JSONArray rows = server.cloud ? new JSONArray(body) : new JSONObject(body).getJSONArray("categories");
        List<String> names = new ArrayList<>();
        for (int i = 0; i < rows.length(); i++) {
            String name = rows.getJSONObject(i).getString("category");
            if (!names.contains(name)) {
                names.add(name);
            }
        }
        names.sort(String.CASE_INSENSITIVE_ORDER);
        return names;
    }

    static JSONObject get(Server server, long id) throws IOException, JSONException {
        if (!server.cloud) {
            return new JSONObject(fetch(server, "/api/reels/" + id, null)).getJSONObject("reel");
        }
        JSONArray rows = new JSONArray(fetch(server, "/rest/v1/reels?select=" + DETAIL_FIELDS + "&id=eq." + id, null));
        if (rows.length() == 0) {
            throw new IOException("Note not found");
        }
        return rows.getJSONObject(0);
    }

    /** Puts a failed or finished reel back in the queue and returns its fresh state. */
    static JSONObject retry(Server server, JSONObject reel) throws IOException, JSONException {
        long id = reel.getLong("id");
        if (server.cloud) {
            JSONObject body = new JSONObject().put("p_url", reel.getString("url")).put("p_force", true);
            fetch(server, "/rest/v1/rpc/add_reel", body.toString());
        } else {
            fetch(server, "/api/reels/" + id + "/retry", "{}");
        }
        return get(server, id);
    }

    static String mediaUrl(Server server, JSONObject reel, String name) {
        String folder = text(reel, "media_url");
        if (folder.isEmpty()) {
            folder = server.cloud
                    ? server.base + "/storage/v1/object/public/media/" + text(reel, "media_key")
                    : server.base + "/media/" + reel.optLong("id");
        }
        return folder + "/" + name;
    }

    /** optString() turns JSON null into the word "null". */
    static String text(JSONObject reel, String field) {
        return reel.isNull(field) ? "" : reel.optString(field, "").trim();
    }

    static String title(JSONObject reel) {
        for (String field : new String[] {"title", "source_title"}) {
            String value = text(reel, field);
            if (!value.isEmpty()) {
                return value;
            }
        }
        return text(reel, "url");
    }

    static List<String> strings(JSONObject reel, String field) {
        List<String> values = new ArrayList<>();
        JSONArray array = reel.optJSONArray(field);
        for (int i = 0; array != null && i < array.length(); i++) {
            values.add(array.optString(i));
        }
        return values;
    }

    static boolean isActive(JSONObject reel) {
        String status = text(reel, "status");
        return !status.equals("done") && !status.equals("error");
    }

    static int statusLabel(JSONObject reel) {
        switch (text(reel, "status")) {
            case "downloading":
                return R.string.status_downloading;
            case "transcribing":
                return R.string.status_transcribing;
            case "analyzing":
                return R.string.status_analyzing;
            case "done":
                return R.string.status_done;
            case "error":
                return R.string.status_error;
            default:
                return R.string.status_queued;
        }
    }

    private static String fetch(Server server, String path, String body) throws IOException {
        Server.Response response = server.request(path, body);
        if (!response.ok()) {
            throw new IOException(SyncEngine.errorDetail(response));
        }
        return response.body;
    }

    private static String encode(String value) throws UnsupportedEncodingException {
        return URLEncoder.encode(value, "UTF-8");
    }
}
