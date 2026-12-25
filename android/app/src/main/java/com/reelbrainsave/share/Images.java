package com.reelbrainsave.share;

import android.graphics.Bitmap;
import android.graphics.BitmapFactory;
import android.util.LruCache;
import android.widget.ImageView;

import java.io.IOException;
import java.net.URL;
import java.net.URLConnection;

/** Loads thumbnails and frames into image views, with a small memory cache. */
final class Images {
    private static final int MAX_WIDTH = 1080;
    private static final LruCache<String, Bitmap> CACHE =
            new LruCache<String, Bitmap>((int) (Runtime.getRuntime().maxMemory() / 8)) {
                @Override
                protected int sizeOf(String key, Bitmap bitmap) {
                    return bitmap.getByteCount();
                }
            };

    private Images() {}

    static void load(ImageView view, String url) {
        if (url.equals(view.getTag()) && view.getDrawable() != null) {
            return;
        }
        view.setTag(url); // list rows are recycled, so a late image must check it is still wanted
        Bitmap cached = CACHE.get(url);
        if (cached != null) {
            view.setImageBitmap(cached);
            return;
        }
        view.setImageDrawable(null);
        Library.POOL.execute(() -> {
            Bitmap bitmap = fetch(url);
            if (bitmap == null) {
                return;
            }
            CACHE.put(url, bitmap);
            view.post(() -> {
                if (url.equals(view.getTag())) {
                    view.setImageBitmap(bitmap);
                }
            });
        });
    }

    private static Bitmap fetch(String url) {
        try {
            URLConnection connection = new URL(url).openConnection();
            connection.setConnectTimeout(10000);
            connection.setReadTimeout(15000);
            byte[] bytes = Server.readAll(connection.getInputStream());
            BitmapFactory.Options options = new BitmapFactory.Options();
            options.inJustDecodeBounds = true;
            BitmapFactory.decodeByteArray(bytes, 0, bytes.length, options);
            options.inJustDecodeBounds = false;
            options.inSampleSize = Math.max(1, options.outWidth / MAX_WIDTH);
            return BitmapFactory.decodeByteArray(bytes, 0, bytes.length, options);
        } catch (IOException exc) {
            return null; // the placeholder background stays
        }
    }
}
