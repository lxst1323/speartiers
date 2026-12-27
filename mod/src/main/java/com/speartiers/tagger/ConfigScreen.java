package com.speartiers.tagger;

import net.minecraft.client.gui.GuiGraphics;
import net.minecraft.client.gui.components.Button;
import net.minecraft.client.gui.components.EditBox;
import net.minecraft.client.gui.screens.Screen;
import net.minecraft.network.chat.Component;

import java.util.ArrayList;
import java.util.List;
import java.util.Map;
import java.util.function.Supplier;

public class ConfigScreen extends Screen {
    private enum Tab { SETTINGS, COLORS, TIERLISTS }

    private final Screen parent;
    private Tab tab = Tab.SETTINGS;
    private EditBox search;
    private Component searchResult = Component.empty();
    private final List<String> colorKeys = new ArrayList<>(Config.defaultColors().keySet());
    private final List<EditBox> colorBoxes = new ArrayList<>();

    public ConfigScreen(Screen parent) {
        super(Component.literal("SpearTiers Config"));
        this.parent = parent;
    }

    @Override
    protected void init() {
        colorBoxes.clear();
        String[] labels = {"Settings", "Tier Colors", "Tierlists"};
        for (Tab t : Tab.values()) {
            Button b = Button.builder(Component.literal(labels[t.ordinal()]), x -> {
                tab = t;
                rebuildWidgets();
            }).bounds(width / 2 - 165 + t.ordinal() * 111, 6, 108, 20).build();
            b.active = t != tab;
            addRenderableWidget(b);
        }
        switch (tab) {
            case SETTINGS -> initSettings();
            case COLORS -> initColors();
            case TIERLISTS -> {
                Button b = Button.builder(Component.literal("SpearTiers (selected)"), x -> {})
                        .bounds(width / 2 - 100, 60, 200, 20).build();
                b.active = false;
                addRenderableWidget(b);
            }
        }
        addRenderableWidget(Button.builder(Component.literal("Done"), x -> onClose())
                .bounds(width / 2 - 75, height - 24, 150, 20).build());
    }

    private void toggle(int row, Supplier<String> label, Runnable change) {
        addRenderableWidget(Button.builder(Component.literal(label.get()), b -> {
            change.run();
            SpearTiers.config.save();
            b.setMessage(Component.literal(label.get()));
        }).bounds(width / 2 - 110, 32 + row * 22, 220, 20).build());
    }

    private static String onOff(boolean value) {
        return value ? "ON" : "OFF";
    }

    private void initSettings() {
        Config c = SpearTiers.config;
        List<String> modes = new ArrayList<>(List.of("all"));
        modes.addAll(SpearTiers.MODES);
        Map<String, String> names = Map.of("all", "All", "spearmace", "SpearMace",
                "cartspear", "CartSpear", "lightspeedmace", "LightspeedMace");
        String[] highest = {"Never", "When Not Found", "Always"};

        toggle(0, () -> "Enabled: " + onOff(c.enabled), () -> c.enabled = !c.enabled);
        toggle(1, () -> "Gamemode: " + names.getOrDefault(c.gamemode, "All"),
                () -> c.gamemode = modes.get((modes.indexOf(c.gamemode) + 1) % modes.size()));
        toggle(2, () -> "Show Retired: " + onOff(c.showRetired), () -> c.showRetired = !c.showRetired);
        toggle(3, () -> "Show Highest Tier: " + highest[c.highest.ordinal()],
                () -> c.highest = Config.Highest.values()[(c.highest.ordinal() + 1) % 3]);
        toggle(4, () -> "Show Gamemode Icons: " + onOff(c.icons), () -> c.icons = !c.icons);
        toggle(5, () -> "Show Tiers in Player List: " + onOff(c.playerList), () -> c.playerList = !c.playerList);
        toggle(6, () -> "Clear Tiers Cache", SpearTiers::refresh);

        search = new EditBox(font, width / 2 - 110, 32 + 7 * 22, 140, 20, Component.literal("Player name"));
        search.setMaxLength(16);
        addRenderableWidget(search);
        addRenderableWidget(Button.builder(Component.literal("Search Player"), b -> searchPlayer())
                .bounds(width / 2 + 32, 32 + 7 * 22, 78, 20).build());
    }

    private void searchPlayer() {
        SpearTiers.Entry e = SpearTiers.findByName(search.getValue().trim());
        if (e == null) {
            searchResult = Component.literal("Player not found");
            return;
        }
        var text = Component.literal(e.name() + ": ");
        for (String mode : SpearTiers.MODES) {
            if (e.tiers().containsKey(mode)) text.append(SpearTiers.tierText(e, mode, true)).append("  ");
        }
        searchResult = text;
    }

    private void initColors() {
        for (int i = 0; i < colorKeys.size(); i++) {
            String key = colorKeys.get(i);
            // two columns so it also fits on small screens
            int x = width / 2 - 140 + (i % 2) * 150;
            int y = 34 + (i / 2) * 24;
            EditBox box = new EditBox(font, x + 46, y, 62, 20, Component.literal(key));
            box.setMaxLength(7);
            box.setValue(SpearTiers.config.colors.get(key));
            box.setResponder(value -> {
                if (value.matches("#[0-9a-fA-F]{6}")) {
                    SpearTiers.config.colors.put(key, value.toUpperCase());
                    SpearTiers.config.save();
                }
            });
            colorBoxes.add(box);
            addRenderableWidget(box);
        }
    }

    @Override
    public void render(GuiGraphics graphics, int mouseX, int mouseY, float delta) {
        super.render(graphics, mouseX, mouseY, delta);
        if (tab == Tab.COLORS) {
            for (int i = 0; i < colorBoxes.size(); i++) {
                EditBox box = colorBoxes.get(i);
                String key = colorKeys.get(i);
                graphics.drawString(font, key, box.getX() - 44, box.getY() + 6, 0xFFFFFFFF);
                graphics.fill(box.getX() + 66, box.getY(), box.getX() + 86, box.getY() + 20,
                        0xFF000000 | SpearTiers.config.color(key));
            }
        } else if (tab == Tab.SETTINGS) {
            graphics.drawCenteredString(font, searchResult, width / 2, 32 + 8 * 22 + 2, 0xFFFFFFFF);
            graphics.drawCenteredString(font, SpearTiers.status(), width / 2, height - 36, 0xFFAAAAAA);
        }
    }

    @Override
    public void onClose() {
        SpearTiers.config.save();
        minecraft.setScreen(parent);
    }
}
