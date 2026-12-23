/*
 * Copyright (c) 2020-2023 The reone project contributors
 *
 * This program is free software: you can redistribute it and/or modify
 * it under the terms of the GNU General Public License as published by
 * the Free Software Foundation, either version 3 of the License, or
 * (at your option) any later version.
 *
 * This program is distributed in the hope that it will be useful,
 * but WITHOUT ANY WARRANTY; without even the implied warranty of
 * MERCHANTABILITY or FITNESS FOR A PARTICULAR PURPOSE.  See the
 * GNU General Public License for more details.
 *
 * You should have received a copy of the GNU General Public License
 * along with this program.  If not, see <https://www.gnu.org/licenses/>.
 */

#include "reone/game/gui/chargen/portraitselect.h"

#include <algorithm>

#include "reone/game/d20/prestige.h"
#include "reone/game/darksidecorrupt.h"
#include "reone/game/di/services.h"
#include "reone/game/game.h"
#include "reone/game/gui/chargen.h"
#include "reone/game/object/creature.h"
#include "reone/game/portrait.h"
#include "reone/game/portraits.h"
#include "reone/game/types.h"
#include "reone/graphics/di/services.h"
#include "reone/gui/control/button.h"
#include "reone/gui/control/label.h"
#include "reone/gui/sceneinitializer.h"
#include "reone/resource/parser/gff/gui.h"
#include "reone/resource/provider/gffs.h"
#include "reone/resource/provider/models.h"
#include "reone/resource/provider/textures.h"
#include "reone/resource/resources.h"
#include "reone/scene/di/services.h"
#include "reone/scene/graphs.h"
#include "reone/scene/node/model.h"
#include "reone/system/randomutil.h"

using namespace reone::audio;

using namespace reone::graphics;
using namespace reone::gui;
using namespace reone::resource;
using namespace reone::scene;

namespace reone {

namespace game {

static constexpr float kModelScale = 0.2f;

namespace {

bool isSpeciesAllowedForClass(const SpeciesSpec &spec, ClassType cls) {
    if (!spec.nonForceOnly) {
        return true;
    }
    return cls != ClassType::JediGuardian &&
           cls != ClassType::JediConsular &&
           cls != ClassType::JediSentinel &&
           !prestige::isPrestigeClass(cls);
}

} // namespace

void PortraitSelection::onGUILoaded() {
    if (!isTSL()) {
        loadBackground(BackgroundType::Menu);
    }

    bindControls();

    setButtonColors(*_controls.BTN_ACCEPT);
    setButtonColors(*_controls.BTN_BACK);

    _controls.BTN_ARRL->setOnClick([this]() {
        _currentPortrait--;
        if (_currentPortrait == -1) {
            _currentPortrait = static_cast<int>(_filteredPortraits.size()) - 1;
        }
        loadCurrentPortrait();
        loadHeadModel();
    });
    _controls.BTN_ARRR->setOnClick([this]() {
        _currentPortrait = (_currentPortrait + 1) % static_cast<int>(_filteredPortraits.size());
        loadCurrentPortrait();
        loadHeadModel();
    });
    _controls.BTN_ACCEPT->setOnClick([this]() {
        Character character(_charGen.character());
        character.appearance = getAppearanceFromCurrentPortrait();
        character.species = currentSpeciesLook();
        _services.scene.graphs.get(kScenePortraitSelect).clear();
        _previewCreature.reset();
        _charGen.setCharacter(std::move(character));
        _charGen.goToNextStep();
        _charGen.openSteps();
    });
    _controls.BTN_BACK->setOnClick([this]() {
        _services.scene.graphs.get(kScenePortraitSelect).clear();
        _previewCreature.reset();
        resetCurrentPortrait();
        _charGen.openSteps();
    });
    addSpeciesPickerControls();
    refreshSpeciesControls();
}

SpeciesLook PortraitSelection::currentSpeciesLook() const {
    const auto &all = allPlayableSpecies();
    if (all.empty() || _speciesIndex >= all.size()) {
        return SpeciesLook {};
    }
    const auto &spec = all[_speciesIndex];
    if (spec.id == "human" && _skinVariant == 0) {
        return SpeciesLook {};
    }
    SpeciesLook look;
    look.speciesId = spec.id;
    look.skinVariant = static_cast<uint8_t>(_skinVariant % std::max<size_t>(1, spec.palettes.size()));
    return look;
}

void PortraitSelection::addSpeciesPickerControls() {
    auto gff = _presentationResources.gffs.get(_resRef, resource::ResType::Gui);
    if (!gff) {
        return;
    }
    auto parsed = resource::generated::parseGUI(*gff);
    auto accept = std::find_if(parsed.CONTROLS.begin(), parsed.CONTROLS.end(), [](const auto &c) { return c.TAG == "BTN_ACCEPT"; });
    if (accept == parsed.CONTROLS.end()) {
        return;
    }
    bool k2Wide = parsed.EXTENT.WIDTH >= 800;
    int rowHeight = 28;
    int rowTop = k2Wide ? 474 : 358;
    int spLeft = k2Wide ? 75 : 54;
    int spW = k2Wide ? 230 : 194;
    int skLeft = k2Wide ? 315 : 254;
    int skW = k2Wide ? 210 : 174;
    int dsLeft = k2Wide ? 535 : 434;
    int dsW = k2Wide ? 190 : 152;

    auto cloneBtn = [&](const char *tag, int left, int width) -> std::shared_ptr<Button> {
        if (auto existing = findControl<Button>(tag)) {
            return existing;
        }
        auto copy = *accept;
        copy.TAG = tag;
        copy.EXTENT.LEFT = left;
        copy.EXTENT.TOP = rowTop;
        copy.EXTENT.WIDTH = width;
        copy.EXTENT.HEIGHT = rowHeight;
        auto ctrl = _gui->newControl(gui::ControlType::Button, tag);
        if (!ctrl) {
            return nullptr;
        }
        ctrl->load(copy);
        auto btn = std::shared_ptr<Button>(static_cast<Button *>(ctrl.release()));
        _gui->addControlToFront(btn, gui::IGUI::ControlCoordinates::Authored);
        if (isTSL() || isK2LayoutInK1()) {
            enableK2ButtonBodyFill(btn);
        } else if (_controls.BTN_ACCEPT) {
            btn->setTintBorderFill(false);
            if (_controls.BTN_ACCEPT->borderOrNull()) {
                btn->setBorder(_controls.BTN_ACCEPT->border());
            }
            btn->setBorderFill("blackfill");
            if (_controls.BTN_ACCEPT->hilightOrNull()) {
                btn->setHilight(_controls.BTN_ACCEPT->hilight());
            }
        }
        setButtonColors(*btn);
        return btn;
    };

    _speciesButton = cloneBtn("BTN_SPECIES", spLeft, spW);
    _skinButton = cloneBtn("BTN_SKIN", skLeft, skW);
    _darkSidePreviewButton = cloneBtn("BTN_DS_PREVIEW", dsLeft, dsW);

    if (_speciesButton) {
        _speciesButton->setOnClick([this]() {
            const auto &all = allPlayableSpecies();
            if (all.empty()) {
                return;
            }
            const ClassType cls = _charGen.character().attributes.getEffectiveClass();
            size_t nextIdx = _speciesIndex;
            for (size_t step = 1; step <= all.size(); ++step) {
                size_t cand = (_speciesIndex + step) % all.size();
                if (isSpeciesAllowedForClass(all[cand], cls)) {
                    nextIdx = cand;
                    break;
                }
            }
            _speciesIndex = nextIdx;
            _skinVariant = 0;
            refreshSpeciesControls();
            loadCurrentPortrait();
            loadHeadModel();
        });
    }
    if (_skinButton) {
        _skinButton->setOnClick([this]() {
            const auto &all = allPlayableSpecies();
            if (_speciesIndex >= all.size() || all[_speciesIndex].palettes.empty()) {
                return;
            }
            _skinVariant = (_skinVariant + 1) % all[_speciesIndex].palettes.size();
            refreshSpeciesControls();
            loadCurrentPortrait();
            loadHeadModel();
        });
    }
    if (_darkSidePreviewButton) {
        _darkSidePreviewButton->setOnClick([this]() {
            _previewDarkSide = !_previewDarkSide;
            refreshSpeciesControls();
            loadCurrentPortrait();
            loadHeadModel();
        });
    }
}

void PortraitSelection::refreshSpeciesControls() {
    const auto &all = allPlayableSpecies();
    if (all.empty()) {
        return;
    }
    if (_speciesIndex >= all.size()) {
        _speciesIndex = 0;
    }
    const auto &spec = all[_speciesIndex];
    size_t palCount = std::max<size_t>(1, spec.palettes.size());
    if (_skinVariant >= palCount) {
        _skinVariant = 0;
    }
    std::string skinLabel = spec.palettes.empty() ? "Default" : spec.palettes[_skinVariant].label;
    if (_speciesButton) {
        _speciesButton->setTextMessage(
            "Species: " + spec.displayName + " (" + std::to_string(_speciesIndex + 1) + "/" + std::to_string(all.size()) + ")");
    }
    if (_skinButton) {
        _skinButton->setTextMessage(
            "Skin: " + skinLabel + " (" + std::to_string(_skinVariant + 1) + "/" + std::to_string(palCount) + ")");
    }
    if (_darkSidePreviewButton) {
        _darkSidePreviewButton->setTextMessage(_previewDarkSide ? "Preview: Dark IV" : "Preview: Neutral");
    }
    if (_controls.SUB_TITLE_LBL) {
        std::string sub = spec.displayName + " - " + skinLabel;
        if (_previewDarkSide) {
            sub += " [Dark IV Preview]";
        }
        _controls.SUB_TITLE_LBL->setTextMessage(sub);
    }
}

void PortraitSelection::setButtonColors(Control &control) {
    Control::Text text(control.text());
    text.color = _baseColor;
    control.setText(std::move(text));

    Control::Border hilight(control.hilight());
    hilight.color = _hilightColor;
    control.setHilight(std::move(hilight));
}

void PortraitSelection::loadHeadModel() {
    auto &sceneGraph = _services.scene.graphs.get(kScenePortraitSelect);
    float aspect = _controls.LBL_HEAD->extent().width / static_cast<float>(_controls.LBL_HEAD->extent().height);

    SceneInitializer(sceneGraph)
        .aspect(aspect)
        .depth(0.1f, 10.0f)
        .modelSupplier(bind(&PortraitSelection::getCharacterModel, this, std::placeholders::_1))
        .modelScale(kModelScale)
        .cameraFromModelNode(_charGen.character().gender == Gender::Male ? "camerahookm" : "camerahookf")
        .invoke();

    _controls.LBL_HEAD->setSceneName(kScenePortraitSelect);
}

std::shared_ptr<ModelSceneNode> PortraitSelection::getCharacterModel(ISceneGraph &sceneGraph) {
    // Create a creature from the current portrait & species selection

    std::shared_ptr<Creature> creature =
        _game.newPresentationCreature(sceneGraph.name());
    creature->setFacing(-glm::half_pi<float>());
    creature->setGender(_charGen.character().gender);
    creature->setAppearance(getAppearanceFromCurrentPortrait());
    creature->equip("g_a_clothes01");
    creature->loadAppearance();
    creature->setGoodEvil(_previewDarkSide ? 0 : 50);
    SpeciesLook look = currentSpeciesLook();
    int previewStage = _previewDarkSide ? 4 : 0;
    const SpeciesSpec *spec = !look.empty() ? findPlayableSpecies(look.speciesId) : nullptr;
    if (!look.empty()) {
        creature->setSpeciesLook(look);
    }
    if (creature->portrait() && _controls.LBL_PORTRAIT) {
        _previewPortraitTex = creature->portrait();
        _controls.LBL_PORTRAIT->setBorderFill(_previewPortraitTex);
    } else if (_controls.LBL_PORTRAIT && _currentPortrait >= 0 && _currentPortrait < static_cast<int>(_filteredPortraits.size())) {
        std::shared_ptr<Texture> basePort;
        if (_previewDarkSide) {
            basePort = _services.game.portraits.getTextureByAppearance(getAppearanceFromCurrentPortrait(), 4);
        }
        if (!basePort) {
            basePort = _services.resource.textures.get(_filteredPortraits[_currentPortrait].resRef, TextureUsage::GUI);
        }
        if (basePort && spec) {
            std::string synName = "__species_cg_port:" + spec->id + ":" +
                                  std::to_string(look.skinVariant) + ":" + std::to_string(previewStage);
            if (auto syn = synthesizeSpeciesTexture(
                    *basePort, synName, *spec, look.skinVariant, look.accentVariant,
                    previewStage, CorruptionRegion::Portrait, _previewDarkSide && spec->authoredDarkBase)) {
                basePort = std::move(syn);
            }
        }
        if (basePort) {
            _previewPortraitTex = std::move(basePort);
            _controls.LBL_PORTRAIT->setBorderFill(_previewPortraitTex);
        }
    }
    creature->updateModelAnimation();
    _previewCreature = creature;

    // Attach creature model to the root scene node

    auto creatureModel = std::static_pointer_cast<ModelSceneNode>(creature->sceneNode());
    float centerZ = 0.0f;
    bool hasCenter = false;
    if (auto *headAtt = dynamic_cast<ModelSceneNode *>(creatureModel->getAttachment("headhook"))) {
        if (auto *hg = headAtt->getNodeByName("head_g")) {
            centerZ = hg->origin().z;
            hasCenter = true;
        }
    }
    if (!hasCenter) {
        if (auto *hg = creatureModel->getNodeByName("head_g")) {
            centerZ = hg->origin().z;
            hasCenter = true;
        } else if (auto *cameraHook = creatureModel->getNodeByName("camerahook")) {
            centerZ = cameraHook->origin().z;
            hasCenter = true;
        }
    }
    if (hasCenter) {
        creature->setPosition(glm::vec3(0.0f, 0.0f, -centerZ));
    }
    auto model = sceneGraph.newModel(*_services.resource.models.get("cghead_light"), ModelUsage::GUI);
    model->attach("cghead_light", *creatureModel);

    return model;
}

int PortraitSelection::getAppearanceFromCurrentPortrait() const {
    switch (_charGen.character().attributes.getEffectiveClass()) {
    case ClassType::Scoundrel:
        return _filteredPortraits[_currentPortrait].appearanceS;
    case ClassType::Soldier:
        return _filteredPortraits[_currentPortrait].appearanceL;
    default:
        return _filteredPortraits[_currentPortrait].appearanceNumber;
    }
}

void PortraitSelection::updatePortraits() {
    _filteredPortraits.clear();
    int sex = _charGen.character().gender == Gender::Female ? 1 : 0;
    for (auto &portrait : _services.game.portraits.portraits()) {
        if (portrait.forPC && portrait.sex == sex) {
            _filteredPortraits.push_back(std::move(portrait));
        }
    }
    resetCurrentPortrait();
}

void PortraitSelection::resetCurrentPortrait() {
    const auto &all = allPlayableSpecies();
    const auto &saved = _charGen.character().species;
    _speciesIndex = 0;
    _skinVariant = 0;
    if (!saved.empty()) {
        const ClassType cls = _charGen.character().attributes.getEffectiveClass();
        for (size_t i = 0; i < all.size(); ++i) {
            if (all[i].id == saved.speciesId && isSpeciesAllowedForClass(all[i], cls)) {
                _speciesIndex = i;
                _skinVariant = saved.skinVariant;
                break;
            }
        }
    }
    if (!all.empty() && _speciesIndex < all.size() &&
        !isSpeciesAllowedForClass(all[_speciesIndex], _charGen.character().attributes.getEffectiveClass())) {
        _speciesIndex = 0;
        _skinVariant = 0;
    }
    int appearance = _charGen.character().appearance;
    auto maybePortrait = std::find_if(_filteredPortraits.begin(), _filteredPortraits.end(), [&appearance](const Portrait &portrait) {
        return portrait.appearanceNumber == appearance ||
               portrait.appearanceS == appearance ||
               portrait.appearanceL == appearance;
    });
    if (maybePortrait != _filteredPortraits.end()) {
        _currentPortrait = static_cast<int>(distance(_filteredPortraits.begin(), maybePortrait));
        loadCurrentPortrait();
        refreshSpeciesControls();
        loadHeadModel();
    } else {
        _currentPortrait = -1;
        refreshSpeciesControls();
    }
}

void PortraitSelection::loadCurrentPortrait() {
    SpeciesLook look = currentSpeciesLook();
    if (!look.empty()) {
        if (const SpeciesSpec *spec = findPlayableSpecies(look.speciesId)) {
            bool female = (_charGen.character().gender == Gender::Female);
            auto policy = resolveSpeciesPortraitPolicy(*spec, female, look.skinVariant, _previewDarkSide ? 4 : 0);
            if (policy.mode != SpeciesPortraitMode::NativePcHuman) {
                return;
            }
        }
    }
    if (_currentPortrait < 0 || _currentPortrait >= static_cast<int>(_filteredPortraits.size())) {
        return;
    }
    std::string resRef(_filteredPortraits[_currentPortrait].resRef);
    std::shared_ptr<Texture> portrait(_services.resource.textures.get(resRef, TextureUsage::GUI));
    _controls.LBL_PORTRAIT->setBorderFill(portrait);
}

} // namespace game

} // namespace reone
