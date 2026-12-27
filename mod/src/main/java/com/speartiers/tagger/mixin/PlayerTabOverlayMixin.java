package com.speartiers.tagger.mixin;

import com.llamalad7.mixinextras.injector.ModifyReturnValue;
import com.speartiers.tagger.SpearTiers;
import net.minecraft.client.gui.components.PlayerTabOverlay;
import net.minecraft.client.multiplayer.PlayerInfo;
import net.minecraft.network.chat.Component;
import org.spongepowered.asm.mixin.Mixin;
import org.spongepowered.asm.mixin.injection.At;

@Mixin(PlayerTabOverlay.class)
public class PlayerTabOverlayMixin {
    @ModifyReturnValue(method = "getNameForDisplay", at = @At("RETURN"))
    private Component speartiers$addTier(Component original, PlayerInfo info) {
        if (!SpearTiers.config.playerList) return original;
        return SpearTiers.decorate(info.getProfile().id(), info.getProfile().name(), original);
    }
}
