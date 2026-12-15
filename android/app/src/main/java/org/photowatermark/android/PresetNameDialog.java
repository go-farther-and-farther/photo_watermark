package org.photowatermark.android;

import android.app.AlertDialog;
import android.content.Context;
import android.text.InputFilter;
import android.widget.EditText;
import android.widget.LinearLayout;
import android.widget.Toast;

import org.json.JSONException;

import java.util.function.Predicate;

final class PresetNameDialog {
    interface Save {
        void write(String title) throws JSONException;
    }

    private PresetNameDialog() {}

    static void open(Context context, String kind, Predicate<String> exists, Save save) {
        EditText name = new EditText(context);
        name.setSingleLine();
        name.setFilters(new InputFilter[]{new InputFilter.LengthFilter(40)});
        name.setHint(kind + "名称");
        LinearLayout field = new LinearLayout(context);
        int inset = Math.round(20 * context.getResources().getDisplayMetrics().density);
        field.setPadding(inset, 0, inset, 0);
        field.addView(name, new LinearLayout.LayoutParams(-1, -2));
        AlertDialog dialog = new AlertDialog.Builder(context).setTitle("保存" + kind).setView(field)
                .setNegativeButton("取消", null).setPositiveButton("保存", null).show();
        dialog.getButton(AlertDialog.BUTTON_POSITIVE).setOnClickListener(v -> {
            String title = name.getText().toString().trim();
            if (title.isEmpty()) {
                name.setError("请输入" + kind + "名称");
                return;
            }
            Runnable write = () -> {
                try {
                    save.write(title);
                    dialog.dismiss();
                    Toast.makeText(context, kind + "已保存", Toast.LENGTH_SHORT).show();
                } catch (JSONException ignored) {
                    Toast.makeText(context, kind + "保存失败", Toast.LENGTH_SHORT).show();
                }
            };
            if (exists.test(title)) {
                new AlertDialog.Builder(context).setMessage("替换同名" + kind + "「" + title + "」？")
                        .setNegativeButton("取消", null)
                        .setPositiveButton("替换", (d, which) -> write.run()).show();
            } else {
                write.run();
            }
        });
    }
}
