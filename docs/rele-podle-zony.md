# Přepínání reproduktorů podle zvoleného Spotify zařízení

Typická situace: na jedné LAŘE visí víc reproduktorů a relé (třeba v iNELSu) určují, které
z nich hrají. Cíl je, aby o tom rozhodovalo, **které zařízení si člověk vybere ve Spotify**.
Například „LARA Terasa“ pustí jen reproduktory u sezení, „LARA All“ k tomu přidá i ty
u bazénu.

Addon od verze 0.5.1 dává do Home Assistantu ke každému rádiu senzor (0.5.0 ho kvůli chybě
nevytvořil). Relé pak přepne obyčejná automatizace v HA.

## 1. Senzor

Každé rádio má senzor `sensor.lr3_lara_XXXXXX`, kde `XXXXXX` je posledních šest znaků MAC
adresy rádia (stejně jako jméno mountu v logu, např. `lara_1030d9`).

| | |
|---|---|
| **stav** | jméno Spotify zařízení, které do rádia právě hraje, přesně jak ho ukazuje aplikace Spotify (`LARA Terasa`, `LARA All`, název vlastní skupiny…), nebo `off` |
| `radio` | jméno rádia |
| `mount` | technické jméno zóny (`lara_1030d9`, `all`, `grp1`…) |
| `spotify` | `playing`, když Spotify do té zóny právě hraje, `idle` při pauze |
| `mac`, `ip` | adresa rádia |
| `drops`, `last_drop` | kolikrát rádio ztratilo spojení audio zóny a kdy naposledy (od 0.5.15) |
| `reboots`, `last_reboot` | kolikrát se rádio vrátilo po restartu a kdy naposledy — počítají se i plánované (výpadek proudu, uložení nastavení) |
| `counted_since` | od kdy se počítá |

**Kde najdu přesná jména senzorů:** v logu addonu hned po startu je řádek
`Home Assistant sensors: sensor.lr3_audiozone (LR3 AudioZone), sensor.lr3_lara_1030d9 (LARA Terasa), …`. Nebo v HA
**Vývojářské nástroje → Stavy** a do filtru napsat `lr3`.

Pár věcí, které je dobré vědět:

- Stav se mění ve chvíli, kdy addon pošle rádiu nový stream, a vrací se na `off`, když zónu
  vypne (po `idle_timeout`). Pauza ve Spotify stav **nemění**, změní se jen atribut
  `spotify` na `idle`. Relé tedy necvaká při každé pauze.
- Senzory vytváří addon přes API, takže v HA nejsou v registru entit: nejdou přejmenovat
  v UI a nemají zařízení. V automatizacích se ale používají normálně podle `entity_id`.
- Po restartu Home Assistantu senzory na pár minut zmizí, než je addon znovu pošle (dělá to
  každých 5 minut). Když se addon vypíná, nastaví je na `unavailable`.

## 2. Jaká zařízení ve Spotify použít

Pro rádio na terase přicházejí v úvahu:

- jeho **vlastní zařízení** („LARA Terasa“), které hraje jen na terase,
- **„LARA All“** (volba `group_name`, lze přejmenovat), které hraje všude včetně terasy,
- **vlastní skupiny** z volby `groups`, které terasu obsahují.

Každé z nich může znamenat jinou sadu reproduktorů. Senzor terasy vždy řekne, které právě
hraje.

Od verze **0.5.11** může skupina obsahovat i **jediné rádio** nebo **všechna rádia** a stejné
rádio může být v kolika skupinách chceš. Pro terasu tak jde udělat třeba:

```yaml
groups:
  - name: Terasa sezení        # jen terasa, jen reproduktory u sezení
    radios: [Terasa]
  - name: ALL Terasa           # celý dům + na terase všechny reproduktory
    radios: [Koupelna, Obývák, Terasa]
  - name: ALL Auta             # celý dům + na terase reproduktor u aut
    radios: [Koupelna, Obývák, Terasa]
```

Každá skupina je ve Spotify samostatné zařízení a senzor terasy ukáže přesně jeho jméno.
Když hrají dvě zařízení, která terasu obsahují, dostane ji to menší (vlastní zařízení
rádia, pak skupiny od nejmenší, nakonec „LARA All“). Jméno skupiny nesmí mít jiné zařízení
(vlastní zařízení rádia, „LARA All“ nebo jiná skupina), jinak ji addon přeskočí a v logu
napíše proč. Každá skupina navíc pouští vlastní Spotify přehrávač, který běží pořád, takže
s nimi neplýtvej. Do verze 0.5.10 musela mít skupina aspoň dvě rádia a nesměla obsahovat
všechna.

## 3. Automatizace

V HA: **Nastavení → Automatizace → Vytvořit → ⋮ → Upravit v YAML** a vložit (entity
přepsat na svoje):

```yaml
alias: Terasa – reproduktory podle Spotify
mode: queued
trigger:
  - platform: state
    entity_id: sensor.lr3_lara_1030d9
action:
  - choose:
      # Jen terasa → hrají všechny tři reproduktory u sezení
      - conditions:
          - condition: state
            entity_id: sensor.lr3_lara_1030d9
            state: "LARA Terasa"
        sequence:
          - service: switch.turn_on
            target:
              entity_id:
                - switch.terasa_repro_2
                - switch.terasa_repro_3
      # Celý dům → na terase jen hlavní reproduktor
      - conditions:
          - condition: state
            entity_id: sensor.lr3_lara_1030d9
            state: "LARA All"
        sequence:
          - service: switch.turn_off
            target:
              entity_id:
                - switch.terasa_repro_2
                - switch.terasa_repro_3
      # Zóna vypnutá → výchozí stav
      - conditions:
          - condition: state
            entity_id: sensor.lr3_lara_1030d9
            state: "off"
        sequence:
          - service: switch.turn_off
            target:
              entity_id:
                - switch.terasa_repro_2
                - switch.terasa_repro_3
```

Stav `unavailable` (addon se vypíná nebo restartuje) nespadá do žádné větve, takže se
nestane nic a relé zůstanou, jak byla.

Stav senzoru je jméno zařízení **přesně** tak, jak je ve Spotify, včetně velkých písmen.
Když skupinu nebo `group_name` přejmenuješ, musíš jméno přepsat i v automatizaci.

## 4. Načasování

Při přepnutí na jiné zařízení addon rádiu nejdřív zastaví starý stream. Rádio zahodí, co
mělo v bufferu, a nový začne hrát až po zhruba dvou a půl vteřinách načítání. Senzor se
změní na začátku téhle pauzy, takže relé přepíná v tichu, ne uprostřed písničky.
Při vypnutí zóny je to stejné.

## 5. Když senzory nejsou vidět

Nejdřív zkontroluj verzi: senzory fungují až od **0.5.1**. Pak hledej v logu addonu:

- `Home Assistant sensors: … sensor.lr3_lara_…`: senzory existují, hledej je ve
  **Vývojářské nástroje → Stavy**,
- `no Supervisor token …`: addon nedostal přístup k API,
- `cannot update the Home Assistant sensors (…)`: API ho odmítlo, důvod je v závorce.

Addon potřebuje přístup k API Home Assistantu, který si od verze 0.5.0 sám vyžádá
v konfiguraci. Pokud to po aktualizaci nefunguje, pomůže addon jednou restartovat.
Přehrávání chyba senzorů nijak neovlivní.
