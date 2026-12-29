# F012 CR0CN200400C10 / TJC ST7701 MIPI / Goodix GT911

This fixture protects the stock initialization behavior for **one** board and
panel combination. It is not a silicon timing specification or proof for every
unit sharing the selector. Other panels, including NV3049, Base K2 and Plus SPI
have independent (and sometimes incomplete or mixed) physical evidence.

Independent firmware provenance: Creality 1.1.8.3 official OTA
https://file2-cdn.creality.com/file/40221eb2684f795cac326080ea3c0135/CR0CN200400C10_R_202610280949_ota_img_V1.1.8.3.img .
Extracted kernel-entry SHA256
`62dc5bc52cd22122eb52291b3d7e22ef56b5a27a0d0165eb365be06f06704e5a`;
appended DTB SHA256 `0288c3b8d3d89ef0f079efcf8f03e61208804cb441cc80a270f7a33038352f00`.
ARM callbacks at 0xc03f3cd8 (power/reset), 0xc03f3dd0 (open flow),
0xc03f3e44 (commands); flow-region SHA256
`24254e881b273d8083048e559ba7053060bd00a71cbc9ca8c0c2a738c5525939`,
command-table SHA256 `464789d76d5ada24e26e59c5dd76c854fe6e528c0047b5a5b160eaea951b1d8b`.
Stock 1.1.8.9 table, reset callbacks and DTB also matched byte-for-byte.

The panel model is derived from the stock reset and executed command delays,
DCS bank/power/wake/pixel-format/display-on transitions, and documented DSI
host registers. The model implements a conservative subset, not the entire
analog panel. It rejects incomplete initialization and invalid video mode by
not showing the framebuffer; it does not infer that the actual Goodix failed.
The Goodix chip remains independent from display power and readiness.

The same frozen profile is exercised by these **original** archives:

| Evidence | Original inner `kernel-test.zip` SHA256 | Exact image SHA256 |
|---|---|---|
| [physically black](https://github.com/carmanspb/k2-unlocked/issues/232#issuecomment-8137134598), 2.0.1 `local-dev-312c6d6-036bf74` | `123eec7851d4736407d2704764903757fd2968e164d8f7b3d7747560b9cdf106` | `428d32fd139b11f55366be50ec1b8ca6bf50cbabb11a42ce0dde327a5177c8a5` |
| [physically visible, 5/5 targets](https://github.com/carmanspb/k2-unlocked/issues/232#issuecomment-8161824801), 2.0.3 `local-dev-69972d6-fbd1af1-13d9f7d-ebcb0c4` | `96baa844a41dec1e10d59820bb8afa6b139e7a6131f353ca3c5c412a1ab0d205` | `ff9975aba884c98a0853bb14db162ff33a5c3065826dc5c84272982c11b8c940` |

Original public sharing comments: https://github.com/carmanspb/k2-unlocked/issues/232#issuecomment-8133173204 and https://github.com/carmanspb/k2-unlocked/issues/232#issuecomment-8139780235 .
AIC8800DC registered in both trials, not associated with a network; the fixture
must not claim a radio-link test. The physical good/bad evidence only establishes
which overall initialization worked, not the unique cause of the black screen.
