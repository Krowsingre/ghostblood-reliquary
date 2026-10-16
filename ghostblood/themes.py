from __future__ import annotations

from dataclasses import dataclass
from PySide6.QtGui import QColor, QPalette


@dataclass(frozen=True)
class ThemeTokens:
    name: str
    window: str
    body: str
    surface: str
    surface_alt: str
    title: str
    menu: str
    text: str
    muted_text: str
    inverse_text: str
    border: str
    accent: str
    hover: str
    pressed: str
    destructive: str
    disabled_bg: str
    disabled_text: str
    input_bg: str
    input_text: str
    selection_bg: str
    selection_text: str
    divider: str
    card_shadow: str
    soft_glow: str



def ghostblood_tokens() -> ThemeTokens:
    """The single approved Ghostblood Reliquary visual system."""
    return ThemeTokens(
        name="ghostblood",
        window="#F3F1EE",
        body="#F3F1EE",
        surface="#F3F0EC",
        surface_alt="#E9E4DE",
        title="transparent",
        menu="#601C1C",
        text="#4A4542",
        muted_text="#817B77",
        inverse_text="#FFF8F2",
        border="#AAA39D",
        accent="#7B2525",
        hover="#8E2C2B",
        pressed="#5C1819",
        destructive="#76201F",
        disabled_bg="#C9C3BE",
        disabled_text="#AAA39E",
        input_bg="#F5F2EE",
        input_text="#4B4643",
        selection_bg="#76201F",
        selection_text="#FFF8F2",
        divider="#9A4C49",
        card_shadow="rgba(48, 42, 38, 0.22)",
        soft_glow="rgba(118, 32, 31, 0.10)",
    )





def build_palette(tokens: ThemeTokens) -> QPalette:
    palette = QPalette()
    palette.setColor(QPalette.ColorRole.Window, QColor(_parse_color(tokens.window, tokens.surface)))
    palette.setColor(QPalette.ColorRole.WindowText, QColor(tokens.text))
    palette.setColor(QPalette.ColorRole.Base, QColor(tokens.input_bg))
    palette.setColor(QPalette.ColorRole.AlternateBase, QColor(tokens.surface_alt))
    palette.setColor(QPalette.ColorRole.Text, QColor(tokens.input_text))
    palette.setColor(QPalette.ColorRole.Button, QColor(tokens.surface))
    palette.setColor(QPalette.ColorRole.ButtonText, QColor(tokens.text))
    palette.setColor(QPalette.ColorRole.Mid, QColor(tokens.border))
    palette.setColor(QPalette.ColorRole.Highlight, QColor(tokens.selection_bg))
    palette.setColor(QPalette.ColorRole.HighlightedText, QColor(tokens.selection_text))
    palette.setColor(QPalette.ColorRole.PlaceholderText, QColor(tokens.disabled_text))
    return palette


def _parse_color(value: str, fallback: str) -> str:
    return value if value.startswith("#") else fallback


def build_stylesheet(tokens: ThemeTokens, scale: float) -> str:
    def px(value: int) -> int:
        return max(1, round(value * scale))

    return f"""
    * {{
        font-family: "Segoe UI";
        font-size: {px(10)}px;
        color: {tokens.text};
        outline: none;
    }}

    QWidget#GhostbloodFrame {{
        background: transparent;
        border: {px(1)}px solid #B9B3AE;
        border-radius: {px(14)}px;
    }}

    QWidget#BodySurface {{
        background: transparent;
        border-radius: {px(14)}px;
    }}

    QWidget#TitleBar {{
        background: transparent;
        border-top-left-radius: {px(14)}px;
        border-top-right-radius: {px(14)}px;
        border-bottom: {px(1)}px solid rgba(132, 49, 47, 150);
    }}

    QLabel#AppIcon {{
        color: {tokens.accent};
        font-size: {px(20)}px;
        font-weight: 700;
    }}

    QLabel#AppTitle {{
        color: #77716D;
        font-family: "Georgia";
        font-size: {px(17)}px;
        font-weight: 400;
    }}

    QPushButton#TitleControlButton,
    QPushButton#TitleControlButton:hover,
    QPushButton#TitleControlButton:pressed,
    QPushButton#TitleControlButton:checked {{
        background: transparent;
        border: none;
        border-radius: 0;
        padding: 0;
    }}

    QWidget#TitleDivider {{
        background: {tokens.border};
        border: none;
    }}

    QStackedWidget#PageStack,
    QWidget#PageSurface {{
        background: transparent;
        border: none;
    }}

    QDialog#ProfileDialog {{
        background: {tokens.surface};
        border: {px(1)}px solid {tokens.border};
        border-radius: {px(12)}px;
    }}

    QLabel#DialogHeading {{
        color: {tokens.text};
        font-size: {px(15)}px;
        font-weight: 700;
    }}

    QPushButton#UrlAddButton {{
        background: transparent;
        color: {tokens.muted_text};
        border: none;
        padding: 0;
    }}

    QPushButton#UrlAddButton:hover {{
        color: {tokens.text};
    }}

    QSlider::groove:horizontal {{
        height: {px(5)}px;
        background: {tokens.surface_alt};
        border-radius: {px(3)}px;
    }}

    QSlider::handle:horizontal {{
        width: {px(13)}px;
        margin: -{px(4)}px 0;
        background: {tokens.selection_bg};
        border-radius: {px(6)}px;
    }}

    QWidget#DownloadCard {{
        background: transparent;
        border: none;
        border-radius: {px(12)}px;
    }}

    QLabel#PageDescription {{
        color: {tokens.muted_text};
        font-size: {px(9)}px;
    }}

    QLabel#BottomVersionLabel {{
        color: #77716D;
        font-family: "Georgia";
        font-size: {px(11)}px;
        font-weight: 400;
    }}

    QLabel#FieldLabel {{
        color: {tokens.text};
        font-size: {px(9)}px;
        font-weight: 600;
    }}

    QLineEdit#SettingsInput {{
        background: {tokens.input_bg};
        color: {tokens.input_text};
        border: {px(1)}px solid {tokens.divider};
        border-radius: {px(9)}px;
        padding: 0 {px(12)}px;
        selection-background-color: {tokens.selection_bg};
        selection-color: {tokens.selection_text};
        font-size: {px(14)}px;
    }}

    QLineEdit#SettingsInput:focus,
    QComboBox#SettingsCombo:focus {{
        border: {px(2)}px solid {tokens.selection_bg};
    }}

    QRadioButton#MediaChoice {{
        background: transparent;
        color: #F3ECE7;
        border: none;
        font-family: "Georgia";
        font-size: {px(14)}px;
        font-weight: 400;
    }}

    QRadioButton,
    QCheckBox {{
        background: transparent;
        color: {tokens.text};
        border: none;
    }}




    QPushButton#SecondaryButton {{
        background: {tokens.surface};
        color: {tokens.text};
        border: {px(1)}px solid {tokens.border};
        border-radius: {px(9)}px;
        font-weight: 600;
        padding: {px(5)}px {px(8)}px;
    }}

    QPushButton#MusicControlButton {{
        background: {tokens.surface};
        color: {tokens.text};
        border: {px(1)}px solid {tokens.border};
        border-radius: {px(9)}px;
        font-family: "Georgia";
        font-size: {px(14)}px;
        font-weight: 400;
        padding: {px(5)}px {px(8)}px;
    }}

    QPushButton#SecondaryButton:hover,
    QPushButton#MusicControlButton:hover {{
        background: {tokens.surface_alt};
        color: {tokens.text};
    }}

    QPushButton#SecondaryButton:disabled,
    QPushButton#PrimaryButton:disabled,
    QPushButton#MusicControlButton:disabled {{
        background: {tokens.disabled_bg};
        color: {tokens.disabled_text};
        border-color: {tokens.border};
    }}

    QPushButton#PrimaryButton {{
        background: transparent;
        color: #FFF8F2;
        border: none;
        border-radius: {px(10)}px;
        font-family: "Georgia";
        font-size: {px(14)}px;
        font-weight: 400;
        padding: 0;
    }}

    QPushButton#PrimaryButton:hover {{
        background: {tokens.hover};
        border-color: {tokens.hover};
        color: {tokens.selection_text};
    }}

    QPushButton#PrimaryButton[cancel="true"] {{
        background: {tokens.destructive};
        color: {tokens.selection_text};
        border-color: {tokens.destructive};
        font-weight: 700;
    }}

    QPushButton#PrimaryButton[cancel="true"]:hover {{
        background: {tokens.pressed};
        border-color: {tokens.pressed};
        color: {tokens.selection_text};
    }}

    QPushButton#PrimaryButton:pressed {{
        background: {tokens.pressed};
        border-color: {tokens.pressed};
        color: {tokens.selection_text};
    }}

    QWidget#Sidebar {{
        background: {tokens.surface_alt};
        border-left: {px(1)}px solid {tokens.border};
        border-bottom-right-radius: {px(14)}px;
    }}

    QComboBox#SettingsCombo {{
        background: {tokens.input_bg};
        color: {tokens.input_text};
        border: {px(1)}px solid {tokens.border};
        border-radius: {px(9)}px;
        padding: 0 {px(10)}px;
    }}

    QComboBox#SettingsCombo QAbstractItemView {{
        background: {tokens.surface};
        color: {tokens.text};
        selection-background-color: {tokens.selection_bg};
        selection-color: {tokens.selection_text};
        border: {px(1)}px solid {tokens.border};
    }}

    QLabel#HistoryUrl {{
        color: {tokens.muted_text};
        font-size: {px(8)}px;
    }}

    QScrollArea#ContentScroll {{
        background: transparent;
        border: none;
    }}

    QScrollArea#ContentScroll > QWidget > QWidget {{
        background: transparent;
    }}

    QScrollBar:vertical {{
        background: transparent;
        width: {px(10)}px;
        margin: 0;
    }}

    QScrollBar::handle:vertical {{
        background: {tokens.border};
        min-height: {px(24)}px;
        border-radius: {px(5)}px;
    }}

    QScrollBar::handle:vertical:hover {{
        background: {tokens.selection_bg};
    }}

    QScrollBar::add-line:vertical,
    QScrollBar::sub-line:vertical,
    QScrollBar::add-page:vertical,
    QScrollBar::sub-page:vertical {{
        height: 0;
        background: transparent;
    }}

    QWidget#NavigationPanel {{
        background: transparent;
        border: none;
    }}

    QMenuBar#MainMenuBar {{
        background: transparent;
        color: {tokens.selection_text};
        font-family: "Georgia";
        font-size: {px(14)}px;
        font-weight: 400;
        border: none;
        padding-left: {px(14)}px;
        spacing: {px(2)}px;
    }}

    QMenuBar#MainMenuBar::item {{
        background: transparent;
        color: {tokens.selection_text};
        padding: {px(4)}px {px(12)}px;
        margin: 0;
        border: none;
        border-radius: 0;
    }}

    QMenuBar#MainMenuBar::item:selected,
    QMenuBar#MainMenuBar::item:pressed {{
        background: {tokens.pressed};
        color: {tokens.selection_text};
    }}


    QWidget#PreviewPage {{
        background: {tokens.window};
        border: none;
    }}

    QWidget#PreviewMediaBackdrop {{
        background: #08090B;
        border: {px(1)}px solid {tokens.border};
        border-radius: {px(10)}px;
    }}

    QVideoWidget#PreviewVideo,
    QVideoWidget#PreviewFullscreenVideo {{
        background: #08090B;
        border: {px(1)}px solid {tokens.border};
        border-radius: {px(10)}px;
    }}

    QLabel#PreviewAudioSurface {{
        background: {tokens.surface_alt};
        border: {px(1)}px solid {tokens.border};
        border-radius: {px(10)}px;
    }}

    QLabel#PreviewFullscreenAudioSurface {{
        background: #08090B;
        border: none;
    }}

    QWidget#PreviewControls {{
        background: transparent;
        border: none;
    }}

    QWidget#PreviewFullscreenWindow {{
        background: #000000;
        border: none;
    }}

    QWidget#PreviewFullscreenControls {{
        background: rgba(0, 0, 0, 176);
        border: {px(1)}px solid rgba(255, 255, 255, 36);
        border-radius: {px(10)}px;
    }}

    QPushButton#PreviewControlButton {{
        background: {tokens.surface};
        color: {tokens.text};
        border: {px(1)}px solid {tokens.border};
        border-radius: {px(10)}px;
        padding: 0 {px(12)}px;
        font-size: {px(10)}px;
        font-weight: 500;
    }}

    QPushButton#PreviewControlButton:hover {{
        color: {tokens.selection_bg};
        border-color: {tokens.selection_bg};
    }}

    QPushButton#PreviewControlButton:pressed {{
        background: {tokens.surface_alt};
    }}

    QPushButton#PreviewControlButton[primary="true"] {{
        background: {tokens.selection_bg};
        color: {tokens.selection_text};
        border-color: {tokens.selection_bg};
    }}

    QPushButton#PreviewControlButton[primary="true"]:hover {{
        background: {tokens.hover};
        color: {tokens.selection_text};
        border-color: {tokens.hover};
    }}

    QPushButton#PreviewControlButton:disabled {{
        background: {tokens.surface_alt};
        color: {tokens.muted_text};
        border-color: {tokens.border};
    }}

    QWidget[preferencesPage="true"] QComboBox#GuideTopicCombo {{
        background: qlineargradient(x1:0, y1:0, x2:0, y2:1,
            stop:0 #2B2928, stop:1 #202020);
        color: #F0E8E1;
        border: {px(1)}px solid #625B56;
        border-radius: {px(6)}px;
        padding: 0 {px(14)}px;
        font-family: "Georgia";
        font-size: {px(10)}px;
        letter-spacing: {px(0.45)}px;
    }}

    QWidget[preferencesPage="true"] QComboBox#GuideTopicCombo:hover,
    QWidget[preferencesPage="true"] QComboBox#GuideTopicCombo:focus {{
        border-color: #B5433E;
        background: #2C2524;
    }}

    QWidget[preferencesPage="true"] QComboBox#GuideTopicCombo::drop-down {{
        width: {px(30)}px;
        border: none;
        border-left: {px(1)}px solid #4E4845;
    }}

    QWidget[preferencesPage="true"] QComboBox#GuideTopicCombo::down-arrow {{
        image: none;
        width: 0;
        height: 0;
        border-left: {px(4)}px solid transparent;
        border-right: {px(4)}px solid transparent;
        border-top: {px(5)}px solid #D4CBC4;
    }}

    QWidget[preferencesPage="true"] QComboBox#GuideTopicCombo QAbstractItemView {{
        background: #211F1F;
        color: #EEE7E1;
        border: {px(1)}px solid #6B625D;
        border-radius: {px(5)}px;
        outline: none;
        padding: {px(5)}px;
        font-family: "Georgia";
        font-size: {px(10)}px;
        selection-background-color: transparent;
        selection-color: #FFF8F2;
    }}

    QWidget[preferencesPage="true"] QLabel#GuideIntroduction {{
        color: #D4CDC7;
        font-family: "Georgia";
        font-size: {px(11)}px;
        line-height: 1.45;
    }}

    QWidget[preferencesPage="true"] QFrame#GuideSeparator {{
        color: #514D49;
        background: #514D49;
        border: none;
        max-height: {px(1)}px;
    }}

    QWidget[preferencesPage="true"] QLabel#GuideStepNumber {{
        color: #C4423D;
        font-family: "Georgia";
        font-size: {px(11)}px;
        font-weight: 600;
    }}

    QWidget[preferencesPage="true"] QLabel#GuideStepTitle {{
        color: #EEE8E2;
        font-family: "Georgia";
        font-size: {px(12)}px;
        font-weight: 600;
    }}

    QWidget[preferencesPage="true"] QLabel#GuideStepDescription {{
        color: #BEB6B0;
        font-family: "Georgia";
        font-size: {px(10)}px;
        line-height: 1.35;
    }}


    QWidget[preferencesPage="true"] QWidget#GuideInformationContent {{
        background: transparent;
        border: none;
    }}

    QWidget[preferencesPage="true"] QLabel#GuideReleaseTitle {{
        color: #C94A45;
        font-family: "Georgia";
        font-size: {px(12)}px;
        font-weight: 700;
    }}


    QWidget[preferencesPage="true"] QLabel#GuideReleaseDate {{
        color: #D0C8C1;
        font-family: "Georgia";
        font-size: {px(9)}px;
    }}

    QWidget[preferencesPage="true"] QLabel#GuideReleaseBody {{
        color: #D8D1CB;
        font-family: "Georgia";
        font-size: {px(10)}px;
        line-height: 1.5;
    }}

    QWidget[preferencesPage="true"] QLabel#GuideInformationBody {{
        color: #D8D1CB;
        font-family: "Georgia";
        font-size: {px(9)}px;
    }}


    QWidget[preferencesPage="true"] QPushButton#GuideQuickLink {{
        background: transparent;
        border: none;
        padding: 0;
    }}



        QLineEdit#UrlBar {{
            background: qlineargradient(x1:0, y1:0, x2:0, y2:1,
                stop:0 rgba(236, 233, 231, 252), stop:1 rgba(223, 220, 218, 252));
            color: #4A4542;
            border: {px(1)}px solid #985653;
            border-radius: {px(8)}px;
            padding: 0 {px(12)}px;
            padding-left: {px(14)}px;
            padding-right: {px(14)}px;
            font-family: "Georgia";
            font-size: {px(14)}px;
            font-weight: 400;
            selection-background-color: #76201F;
            selection-color: #FFF8F2;
        }}

        QLineEdit#UrlBar:focus {{
            border: {px(1)}px solid #76201F;
        }}

        QPushButton#NavigationActionButton {{
            font-family: "Georgia";
            font-size: {px(14)}px;
            font-weight: 400;
        }}

        QLabel#FutureFunctionLabel {{
            font-family: "Georgia";
            color: #F3ECE7;
            font-size: {px(14)}px;
            font-weight: 400;
        }}


        QWidget[preferencesPage="true"] QWidget#PreferencesSurface,
        QWidget[preferencesPage="true"] QWidget#PreferencesSectionSurface,
        QWidget[preferencesPage="true"] QWidget#PreferencesPreviewGroup,
        QWidget[preferencesPage="true"] QWidget#PreferencesScalePanel {{
            background: transparent;
            border: none;
        }}

        QWidget[preferencesPage="true"] QPushButton#PreferencesSidebarButton {{
            background: transparent;
            color: #625D58;
            border: none;
            padding-left: {px(12)}px;
            text-align: left;
            font-family: "Georgia";
            font-size: {px(11)}px;
            font-weight: 400;
            letter-spacing: {px(1)}px;
        }}

        QWidget[preferencesPage="true"] QPushButton#PreferencesSidebarButton:hover {{
            color: #8F3D39;
        }}

        QWidget[preferencesPage="true"] QPushButton#PreferencesSidebarButton[selected="true"],
        QWidget[preferencesPage="true"] QPushButton#PreferencesSidebarButton:checked {{
            color: #9A4B48;
        }}

        QWidget[preferencesPage="true"] QLabel#MinimalPreferenceTitle {{
            background: transparent;
            color: #34302E;
            font-family: "Georgia";
            font-size: {px(10)}px;
            font-weight: 500;
            letter-spacing: {px(1)}px;
        }}

        QWidget[preferencesPage="true"] QLabel#MinimalPreferenceDescription {{
            background: transparent;
            color: #706762;
            font-family: "Georgia";
            font-size: {px(8)}px;
            font-weight: 400;
        }}

        QWidget[preferencesPage="true"] QLabel#PreferencesScaleMark,
        QWidget[preferencesPage="true"] QLabel#InterfaceScaleValue {{
            color: #625D58;
            font-family: "Georgia";
            font-size: {px(9)}px;
            font-weight: 400;
        }}

        QWidget[preferencesPage="true"] QPushButton#ScaleChoice {{
            background: rgba(255, 255, 255, 60);
            color: #625D58;
            border: {px(1)}px solid #B7AFA8;
            border-radius: {px(4)}px;
            font-family: "Georgia";
            font-size: {px(8)}px;
            font-weight: 400;
            padding: 0;
        }}

        QWidget[preferencesPage="true"] QPushButton#ScaleChoice:hover {{
            border-color: #9A4B48;
            color: #8F3D39;
        }}

        QWidget[preferencesPage="true"] QPushButton#ScaleChoice[selected="true"],
        QWidget[preferencesPage="true"] QPushButton#ScaleChoice:checked {{
            background: #9D2926;
            color: #FFF8F2;
            border-color: #7B2525;
        }}

        QWidget[preferencesPage="true"] QSlider#InterfaceScaleSlider::groove:horizontal {{
            height: {px(3)}px;
            background: #C8C1BB;
            border-radius: {px(2)}px;
        }}

        QWidget[preferencesPage="true"] QSlider#InterfaceScaleSlider::sub-page:horizontal {{
            background: #A94743;
            border-radius: {px(2)}px;
        }}

        QWidget[preferencesPage="true"] QSlider#InterfaceScaleSlider::handle:horizontal {{
            width: {px(12)}px;
            margin: -{px(5)}px 0;
            background: #F3F0EC;
            border: {px(1)}px solid #9F9791;
            border-radius: {px(6)}px;
        }}

        QWidget[preferencesPage="true"] QPushButton#PreferenceDefaultFolderControl,
        QWidget[preferencesPage="true"] QComboBox#PreferenceDefaultQualityControl {{
            background: rgba(255, 255, 255, 95);
            color: #514B47;
            border: {px(1)}px solid #B7AFA8;
            border-radius: {px(5)}px;
            padding: 0 {px(7)}px;
            font-family: "Georgia";
            font-size: {px(8)}px;
            font-weight: 400;
        }}

        QWidget[preferencesPage="true"] QPushButton#PreferenceDefaultFolderControl:hover,
        QWidget[preferencesPage="true"] QComboBox#PreferenceDefaultQualityControl:hover,
        QWidget[preferencesPage="true"] QComboBox#PreferenceDefaultQualityControl:focus {{
            border-color: #9A4B48;
            color: #8F3D39;
            background: #2D2423;
        }}

        QWidget[preferencesPage="true"] QComboBox#PreferenceDefaultQualityControl QAbstractItemView {{
            background: #F2EFEB;
            color: #514B47;
            border: {px(1)}px solid #B7AFA8;
            outline: none;
            padding: {px(3)}px;
            selection-background-color: #9D2926;
            selection-color: #FFF8F2;
        }}

        QWidget[preferencesPage="true"] QPushButton#PreferencesMaintenanceButton,
        QWidget[preferencesPage="true"] QPushButton#PreferencesRestoreButton {{
            background: rgba(255, 255, 255, 45);
            color: #625D58;
            border: {px(1)}px solid #AFA7A1;
            border-radius: {px(5)}px;
            font-family: "Georgia";
            font-size: {px(8)}px;
            padding: 0;
        }}

        QWidget[preferencesPage="true"] QPushButton#PreferencesMaintenanceButton {{
            font-weight: 400;
        }}

        QWidget[preferencesPage="true"] QPushButton#PreferencesMaintenanceButton:hover,
        QWidget[preferencesPage="true"] QPushButton#PreferencesRestoreButton:hover {{
            border-color: #9A4B48;
            color: #8F3D39;
        }}

        QWidget[preferencesPage="true"] QPushButton#PreferencesMaintenanceButton:hover {{
            background: #2A2423;
        }}

        QWidget[preferencesPage="true"] QPushButton#PreferencesMaintenanceButton:disabled {{
            background: #1D1D1D;
            color: #A9A19B;
            border-color: #D1CBC5;
        }}

        QWidget[preferencesPage="true"] QLabel#HistoryUrl {{
            color: #716863;
            font-family: "Georgia";
            font-size: {px(10)}px;
        }}

        QWidget[preferencesPage="true"] QLabel#PreferencesSubsectionTitle {{
            background: transparent;
            color: #8F3D39;
            font-family: "Georgia";
            font-size: {px(10)}px;
            font-weight: 500;
            letter-spacing: {px(2)}px;
        }}

        QWidget[preferencesPage="true"] QPushButton#HistoryFilterButton {{
            background: transparent;
            color: #625D58;
            border: none;
            border-right: {px(1)}px solid #D1CBC5;
            font-family: "Georgia";
            font-size: {px(8)}px;
            padding: 0;
        }}

        QWidget[preferencesPage="true"] QPushButton#HistoryFilterButton:hover {{
            color: #8F3D39;
        }}

        QWidget[preferencesPage="true"] QPushButton#HistoryFilterButton[selected="true"],
        QWidget[preferencesPage="true"] QPushButton#HistoryFilterButton:checked {{
            background: #9D2926;
            color: #FFF8F2;
            border: {px(1)}px solid #7B2525;
            border-radius: {px(12)}px;
        }}

        QWidget[preferencesPage="true"] QPushButton#HistoryOutlineButton {{
            background: rgba(255, 255, 255, 35);
            color: #8F3D39;
            border: {px(1)}px solid #B56C66;
            border-radius: {px(5)}px;
            font-family: "Georgia";
            font-size: {px(8)}px;
            padding: 0;
        }}

        QWidget[preferencesPage="true"] QPushButton#HistoryOutlineButton:hover {{
            background: rgba(157, 41, 38, 18);
            border-color: #8F3D39;
        }}

        QWidget[preferencesPage="true"] QWidget#HistoryTablePanel {{
            background: rgba(255, 255, 255, 28);
            border: {px(1)}px solid rgba(168, 158, 151, 155);
            border-radius: {px(7)}px;
        }}

        QWidget[preferencesPage="true"] QLabel#HistoryTableHeader {{
            background: transparent;
            color: #625D58;
            font-family: "Georgia";
            font-size: {px(7)}px;
            font-weight: 500;
        }}

        QWidget[preferencesPage="true"] QWidget#HistoryTableRow {{
            background: transparent;
            border: none;
            border-top: {px(1)}px solid rgba(190, 181, 174, 125);
        }}

        QWidget[preferencesPage="true"] QLabel#HistoryTableCell,
        QWidget[preferencesPage="true"] QLabel#HistoryTableUrl,
        QWidget[preferencesPage="true"] QLabel#HistoryStatus {{
            background: transparent;
            color: #625D58;
            border: none;
            font-family: "Georgia";
            font-size: {px(7)}px;
        }}

        QWidget[preferencesPage="true"] QLabel#HistoryTableUrl {{
            color: #514B47;
        }}

        QWidget[preferencesPage="true"] QLabel#HistoryStatus[status="completed"] {{
            color: #638A4D;
        }}

        QWidget[preferencesPage="true"] QLabel#HistoryStatus[status="failed"] {{
            color: #B14A45;
        }}

        QWidget[preferencesPage="true"] QLabel#HistoryStatus[status="cancelled"] {{
            color: #77716C;
        }}

        QWidget[preferencesPage="true"] QPushButton#HistoryActionButton,
        QWidget[preferencesPage="true"] QPushButton#HistoryPageButton,
        QWidget[preferencesPage="true"] QPushButton#QuickRedownloadAdd {{
            background: transparent;
            color: #9A4B48;
            border: none;
            font-family: "Georgia";
            font-size: {px(10)}px;
            padding: 0;
        }}

        QWidget[preferencesPage="true"] QPushButton#HistoryActionButton:hover,
        QWidget[preferencesPage="true"] QPushButton#HistoryPageButton:hover,
        QWidget[preferencesPage="true"] QPushButton#QuickRedownloadAdd:hover {{
            color: #6B1C1A;
        }}

        QWidget[preferencesPage="true"] QPushButton#HistoryActionButton:disabled,
        QWidget[preferencesPage="true"] QPushButton#HistoryPageButton:disabled,
        QWidget[preferencesPage="true"] QPushButton#QuickRedownloadAdd:disabled {{
            color: #BDB6B0;
        }}

        QWidget[preferencesPage="true"] QLabel#HistoryPageLabel,
        QWidget[preferencesPage="true"] QLabel#HistoryOrLabel,
        QWidget[preferencesPage="true"] QLabel#HistoryEmptyLabel {{
            background: transparent;
            color: #706762;
            font-family: "Georgia";
            font-size: {px(8)}px;
        }}

        QWidget[preferencesPage="true"] QLineEdit#QuickRedownloadInput {{
            background: rgba(255, 255, 255, 80);
            color: #514B47;
            border: {px(1)}px solid #B7AFA8;
            border-radius: {px(5)}px;
            padding: 0 {px(34)}px 0 {px(9)}px;
            font-family: "Georgia";
            font-size: {px(8)}px;
        }}

        QWidget[preferencesPage="true"] QLineEdit#QuickRedownloadInput:focus {{
            border-color: #9A4B48;
        }}
        QWidget[preferencesPage="true"] QComboBox#PreferenceDefaultQualityControl::drop-down {{
            border: none;
            border-left: {px(1)}px solid #4E4845;
            width: {px(22)}px;
        }}

        QWidget[preferencesPage="true"] QComboBox#PreferenceDefaultQualityControl::down-arrow {{
            image: none;
            width: 0;
            height: 0;
            border-left: {px(3)}px solid transparent;
            border-right: {px(3)}px solid transparent;
            border-top: {px(4)}px solid #D3C9C2;
        }}

        QWidget[preferencesPage="true"] QRadioButton,
        QWidget[preferencesPage="true"] QPushButton#SecondaryButton,
        QWidget[preferencesPage="true"] QPushButton#PrimaryButton,
        QWidget[preferencesPage="true"] QComboBox#SettingsCombo,
        QWidget[preferencesPage="true"] QLineEdit#SettingsInput {{
            font-family: "Georgia";
            font-size: {px(10)}px;
        }}



    QToolTip {{
        background: {tokens.surface};
        color: {tokens.text};
        border: {px(1)}px solid {tokens.border};
        padding: {px(4)}px;
    }}
    """
