package org.photowatermark.android;

import android.app.AlertDialog;
import android.content.Context;
import android.content.SharedPreferences;
import android.text.InputFilter;
import android.widget.ArrayAdapter;
import android.widget.CheckBox;
import android.widget.EditText;
import android.widget.LinearLayout;
import android.widget.ScrollView;
import android.widget.Spinner;
import android.widget.TextView;
import android.widget.Toast;

import org.json.JSONException;
import org.json.JSONObject;

import java.util.ArrayList;
import java.util.Collections;
import java.util.function.BiConsumer;

final class CardTemplateEditor {
    private static final int[] FIELDS = {CardOptions.CAMERA, CardOptions.LENS, CardOptions.PARAMETERS,
            CardOptions.DATE, CardOptions.SIGNATURE, CardOptions.LOGO};
    private static final String[] LABELS = {"相机名", "镜头", "曝光参数", "拍摄日期", "签名", "Logo"};
    private static final String PROFILE_KEY = "card_profiles";

    private CardTemplateEditor() {}

    static void open(Context context, SharedPreferences prefs, CardOptions current, String currentSignature,
                     BiConsumer<CardOptions, String> apply) {
        LinearLayout content = new LinearLayout(context);
        content.setOrientation(LinearLayout.VERTICAL);
        int pad = Math.round(context.getResources().getDisplayMetrics().density * 20);
        content.setPadding(pad, 0, pad, pad);
        CheckBox[] checks = new CheckBox[FIELDS.length];
        for (int i = 0; i < checks.length; i++) {
            checks[i] = new CheckBox(context);
            checks[i].setText(LABELS[i]);
            checks[i].setChecked(current.has(FIELDS[i]));
            content.addView(checks[i]);
        }
        EditText camera = field(context, "相机名缺失时显示", 100);
        camera.setText(current.manualCamera());
        content.addView(camera);
        EditText signature = field(context, "签名内容", 140);
        signature.setText(currentSignature);
        content.addView(signature);
        Spinner theme = new Spinner(context);
        CardOptions.Theme[] themes = CardOptions.Theme.values();
        String[] choices = new String[themes.length];
        for (int i = 0; i < themes.length; i++) {
            choices[i] = themes[i].label;
        }
        ArrayAdapter<String> adapter = new ArrayAdapter<>(context, android.R.layout.simple_spinner_item, choices);
        adapter.setDropDownViewResource(android.R.layout.simple_spinner_dropdown_item);
        theme.setAdapter(adapter);
        theme.setContentDescription("参数卡配色");
        theme.setSelection(current.theme().ordinal());
        TextView themeLabel = new TextView(context);
        themeLabel.setText("配色");
        content.addView(themeLabel);
        content.addView(theme);

        EditText name = field(context, "模板名称", 40);
        content.addView(name);
        var save = new android.widget.Button(context);
        save.setText("另存模板");
        content.addView(save);
        var load = new android.widget.Button(context);
        load.setText("选用已存模板");
        content.addView(load);
        save.setOnClickListener(view -> {
            String title = name.getText().toString().trim();
            if (title.isEmpty()) {
                name.setError("请输入模板名称");
                return;
            }
            CardOptions options = selection(checks, camera, theme);
            try {
                JSONObject profiles = profiles(prefs);
                profiles.put(title, new JSONObject().put("fields", options.fields())
                        .put("camera", options.manualCamera()).put("theme", options.theme().ordinal())
                        .put("signature", signature.getText().toString()));
                prefs.edit().putString(PROFILE_KEY, profiles.toString()).apply();
                Toast.makeText(context, "模板已保存", Toast.LENGTH_SHORT).show();
            } catch (JSONException error) {
                Toast.makeText(context, "模板保存失败", Toast.LENGTH_SHORT).show();
            }
        });
        load.setOnClickListener(view -> {
            JSONObject profiles = profiles(prefs);
            ArrayList<String> names = new ArrayList<>();
            profiles.keys().forEachRemaining(names::add);
            Collections.sort(names);
            if (names.isEmpty()) {
                Toast.makeText(context, "还没有已保存的模板", Toast.LENGTH_SHORT).show();
                return;
            }
            new AlertDialog.Builder(context).setTitle("选用模板")
                    .setItems(names.toArray(new String[0]), (dialog, index) -> {
                        String title = names.get(index);
                        JSONObject profile = profiles.optJSONObject(title);
                        if (profile == null) {
                            return;
                        }
                        int mask = profile.optInt("fields", CardOptions.DEFAULT.fields());
                        for (int i = 0; i < checks.length; i++) {
                            checks[i].setChecked((mask & FIELDS[i]) != 0);
                        }
                        name.setText(title);
                        camera.setText(profile.optString("camera", ""));
                        signature.setText(profile.optString("signature", ""));
                        theme.setSelection(Math.max(0, Math.min(themes.length - 1, profile.optInt("theme", 0))));
                    }).show();
        });
        ScrollView scroll = new ScrollView(context);
        scroll.addView(content);
        new AlertDialog.Builder(context).setTitle("水印模板").setView(scroll)
                .setNegativeButton("取消", null).setPositiveButton("应用", (dialog, button) ->
                        apply.accept(selection(checks, camera, theme), signature.getText().toString())).show();
    }

    private static EditText field(Context context, String hint, int limit) {
        EditText field = new EditText(context);
        field.setSingleLine();
        field.setHint(hint);
        field.setFilters(new InputFilter[]{new InputFilter.LengthFilter(limit)});
        return field;
    }

    private static CardOptions selection(CheckBox[] checks, EditText camera, Spinner theme) {
        int mask = 0;
        for (int i = 0; i < checks.length; i++) {
            if (checks[i].isChecked()) {
                mask |= FIELDS[i];
            }
        }
        return new CardOptions(mask, camera.getText().toString().trim(),
                CardOptions.Theme.values()[theme.getSelectedItemPosition()]);
    }

    private static JSONObject profiles(SharedPreferences prefs) {
        try {
            return new JSONObject(prefs.getString(PROFILE_KEY, "{}"));
        } catch (JSONException error) {
            return new JSONObject();
        }
    }
}
