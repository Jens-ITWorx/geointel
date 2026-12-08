import pytest

from scripts.render_operator_yolo_label_qa_contact_sheets import (
    CONTACT_SHEET_NAME_TEMPLATE,
    build_label_highlights,
    build_relationship_highlights,
    filter_tiles_by_samples,
)


TILES = [
    {"sample_slug": "genk-industry-train"},
    {"sample_slug": "lokeren-ribbon-train"},
    {"sample_slug": "ostend-coastal-train"},
]


def test_filter_tiles_by_samples_keeps_only_explicit_samples() -> None:
    assert filter_tiles_by_samples(
        TILES, ["genk-industry-train", "ostend-coastal-train"]
    ) == [
        TILES[0],
        TILES[2],
    ]


def test_filter_tiles_by_samples_rejects_missing_sample() -> None:
    with pytest.raises(ValueError, match="absent from summary"):
        filter_tiles_by_samples(TILES, ["missing"])


def test_filter_tiles_by_samples_without_filter_preserves_tiles() -> None:
    assert filter_tiles_by_samples(TILES, []) is TILES


def test_contact_sheet_name_template_is_stable_and_one_indexed() -> None:
    assert CONTACT_SHEET_NAME_TEMPLATE.format(index=1) == "contact_sheet_001.png"
    assert CONTACT_SHEET_NAME_TEMPLATE.format(index=12) == "contact_sheet_012.png"


def test_relationship_highlights_bind_indices_and_preserve_highest_priority() -> None:
    summary = {
        "flagged_tiles": [
            {
                "label_path": "/data/tile.txt",
                "relationships": [
                    {
                        "relationship": "possible_nested",
                        "first_index": 2,
                        "second_index": 4,
                    },
                    {
                        "relationship": "exact_duplicate",
                        "first_index": 2,
                        "second_index": 5,
                    },
                    {
                        "relationship": "near_duplicate",
                        "first_index": 6,
                        "second_index": 7,
                    },
                ],
            }
        ]
    }

    assert build_relationship_highlights(summary) == {
        "/data/tile.txt": {
            2: "exact_duplicate",
            4: "possible_nested",
            5: "exact_duplicate",
            6: "near_duplicate",
            7: "near_duplicate",
        }
    }


def test_label_highlights_support_outliers_with_stable_priority() -> None:
    summary = {
        "flagged_tiles": [
            {
                "label_path": "/data/tile.txt",
                "outliers": [
                    {"category": "tile_edge", "index": 3},
                    {"category": "small_dimension", "index": 3},
                    {"category": "extreme_aspect_ratio", "index": 4},
                ],
            }
        ]
    }

    assert build_label_highlights(summary) == {
        "/data/tile.txt": {
            3: "small_dimension",
            4: "extreme_aspect_ratio",
        }
    }
