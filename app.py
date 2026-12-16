"""Tableau de bord Twitch Analytics.

Lancement : python -m streamlit run app.py
Les règles de nettoyage et les indicateurs sont ceux du notebook Twitch_Analytics_Helix.ipynb.
"""
from datetime import datetime, timezone
from pathlib import Path

import altair as alt
import numpy as np
import pandas as pd
import streamlit as st

FICHIER = Path(__file__).resolve().parent / 'twitch_helix_7jours.csv'
URL = 'https://raw.githubusercontent.com/Shrod18/TwitchAnalytics/main/twitch_helix_7jours.csv'
SOURCES = {'GitHub (dernier relevé)': URL, 'Fichier local': str(FICHIER)}

SEUIL_VIEWERS = 1000
INTERVALLE_PREVU_H = 4
RELEVES_PREVUS = 7 * 24 // INTERVALLE_PREVU_H
COUPURE_CAMPAGNE_J = 3        # au-delà de 3 jours sans relevé : nouvelle campagne
JEU = 'Grand Theft Auto VI'
TRANCHES = ['Nuit (0-6 h)', 'Matin (6-12 h)', 'Après-midi (12-18 h)', 'Soir (18-24 h)']
TAILLES = ['< 50 000', '50 000 à 250 000', '250 000 à 1 M', '> 1 M']
DUREES = ['< 1 h', '1-3 h', '3-6 h', '6-12 h', '12-24 h', '> 24 h']
BLEU, ORANGE = '#257de0', '#f47230'
AXE = "replace(format(datum.value, ','), regexp(',', 'g'), ' ')"   # 12 345 et non 12,345


# --- Données -----------------------------------------------------------------

def transformer(brut):
    """Mêmes contrôles que l'ETL du notebook. Renvoie les lignes valides et le nombre de rejets."""
    d = brut.copy()
    d['slot'] = pd.to_datetime(d.scheduled_at, utc=True, errors='coerce', format='ISO8601')
    for c in ['viewer_count', 'follower_count', 'stream_duration_minutes']:
        d[c] = pd.to_numeric(d[c], errors='coerce')
    valide = (d.slot.notna() & d.stream_id.notna() & d.user_id.notna() & d.viewer_count.ge(SEUIL_VIEWERS)
              & ~d.duplicated(['slot', 'stream_id']))
    d = d[valide].sort_values('slot').copy()

    paris = d.slot.dt.tz_convert('Europe/Paris')
    d['heure'] = paris.dt.tz_localize(None)        # heure de Paris, affichée telle quelle
    d['date'] = paris.dt.date
    d['tranche'] = pd.Categorical([TRANCHES[h // 6] for h in paris.dt.hour], TRANCHES, ordered=True)
    d['game_name'] = d.game_name.fillna('Catégorie inconnue').str.strip()
    d['statut'] = d.broadcaster_type.fillna('aucun')
    d['contenu'] = np.where(d.game_name.eq(JEU), 'GTA VI', 'Autres contenus')
    d['duree'] = pd.cut(d.stream_duration_minutes / 60, [-1, 1, 3, 6, 12, 24, np.inf], labels=DUREES)
    slots = pd.Series(sorted(d.slot.unique()))
    numeros = slots.diff().gt(pd.Timedelta(days=COUPURE_CAMPAGNE_J)).cumsum() + 1
    d['campagne'] = d.slot.map(dict(zip(slots, numeros)))
    return d.reset_index(drop=True), int((~valide).sum())


@st.cache_data(ttl=600, show_spinner='Chargement des relevés…')
def charger(source):
    return transformer(pd.read_csv(source, encoding='utf-8-sig', low_memory=False))


# --- Affichage ---------------------------------------------------------------

def nb(x, d=0):
    """Nombre au format français : 12 345,6"""
    return '–' if pd.isna(x) else f'{x:,.{d}f}'.replace(',', ' ').replace('.', ',')


def barres(t, x, y, titre_y, ordre=None, horizontal=False, info=None):
    """Barres avec leur valeur. `info` : colonne d'effectif montrée au survol."""
    t = t.assign(**{x: t[x].astype(str), 'Valeur': t[y].map(nb)})
    bulles = [alt.Tooltip(f'{x}:N', title=' '), alt.Tooltip('Valeur:N', title=titre_y)]
    if info:
        bulles.append(alt.Tooltip(f'{info}:Q', title=info.capitalize()))
    cat = dict(sort=ordre or list(t[x]), title=None)
    val = alt.Axis(labelExpr=AXE, tickCount=5)
    if horizontal:
        base = alt.Chart(t).encode(y=alt.Y(f'{x}:N', axis=alt.Axis(labelLimit=220), **cat), x=alt.X(f'{y}:Q', title=titre_y, axis=val), tooltip=bulles)
        texte = base.mark_text(align='left', dx=5, color='gray').encode(text='Valeur:N')
        return (base.mark_bar(color=BLEU, cornerRadiusEnd=4, size=18) + texte).properties(height=max(120, 32 * len(t)))
    base = alt.Chart(t).encode(x=alt.X(f'{x}:N', axis=alt.Axis(labelAngle=0, labelLimit=0, labelExpr="split(datum.label, ' (')[1] ? [split(datum.label, ' (')[0], '(' + split(datum.label, ' (')[1]] : datum.label"), **cat), y=alt.Y(f'{y}:Q', title=titre_y, axis=val), tooltip=bulles)
    texte = base.mark_text(dy=-8, color='gray').encode(text='Valeur:N')
    return (base.mark_bar(color=BLEU, cornerRadiusEnd=4, size=40) + texte).properties(height=300)


def courbes(t, y, titre_y, serie=None, maximum=None, suffixe='', couleur_ligne=BLEU):
    """Une colonne par campagne, pour ne pas relier deux périodes éloignées."""
    campagnes = sorted(t.campagne.unique())
    haut = maximum or max(1, t[y].max() * 1.05)
    t = t.assign(Valeur=t[y].map(lambda v: nb(v, 1 if suffixe else 0) + suffixe))
    for col, k in zip(st.columns(len(campagnes)), campagnes):
        z = t[t.campagne.eq(k)]
        couleur = (alt.Color(f'{serie}:N', title=None, legend=alt.Legend(orient='top'), scale=alt.Scale(domain=['GTA VI', 'Autres contenus'], range=[ORANGE, BLEU]))
                   if serie else alt.value(couleur_ligne))
        bulles = [alt.Tooltip('heure:T', title='Relevé (Paris)', format='%d/%m %H:%M'), alt.Tooltip('Valeur:N', title=titre_y)]
        if serie:
            bulles.insert(0, alt.Tooltip(f'{serie}:N', title=' '))
        c = alt.Chart(z).mark_line(strokeWidth=2, point=alt.OverlayMarkDef(size=60)).encode(
            x=alt.X('heure:T', title=f'Campagne {k} (heure de Paris)', axis=alt.Axis(format='%d/%m' if z.date.nunique() > 1 else '%d/%m %H:%M', tickCount=7 if z.date.nunique() > 1 else 2, labelOverlap=True)),
            y=alt.Y(f'{y}:Q', title=titre_y, scale=alt.Scale(domain=[0, haut]), axis=alt.Axis(labelExpr=AXE, tickCount=5)),
            color=couleur, tooltip=bulles).properties(height=300)
        col.altair_chart(c)


def comparer_sept_jours(d):
    """Premier relevé comparé au plus proche de J+7, à 3 h près (comme dans le notebook)."""
    slots = sorted(d.slot.unique())
    s0 = slots[0]
    ecart = lambda s: abs(s - s0 - pd.Timedelta(days=7))
    s1 = min(slots, key=ecart)
    if ecart(s1) > pd.Timedelta(hours=3):
        return None
    lignes = {}
    for s in (s0, s1):
        x = d[d.slot.eq(s)]
        g, a = x[x.contenu.eq('GTA VI')].viewer_count, x[x.contenu.ne('GTA VI')].viewer_count
        lignes[x.heure.iloc[0].strftime('%d/%m/%Y %H:%M')] = {
            'Audience GTA VI': g.sum(), 'Audience autres contenus': a.sum(), 'Streams GTA VI': len(g),
            'Streams autres contenus': len(a), 'Médiane par stream GTA VI': g.median(), 'Médiane par stream autres': a.median()}
    t = pd.DataFrame(lignes)
    evolution = 100 * (t.iloc[:, 1] / t.iloc[:, 0].replace(0, np.nan) - 1)
    t = t.map(nb)
    t['Évolution'] = evolution.map(lambda v: '–' if pd.isna(v) else f'{v:+.0f} %')
    return t


# --- Page --------------------------------------------------------------------

st.set_page_config(page_title='Twitch Analytics', page_icon='📊', layout='wide')
st.title('Twitch Analytics')

with st.sidebar:
    st.header('Données')
    source = st.radio('Source', list(SOURCES), help='GitHub contient le dernier relevé. Le fichier local dépend de ton dernier git pull.')
    if st.button('Actualiser', width='stretch'):
        charger.clear()

try:
    df, rejets = charger(SOURCES[source])
except Exception as err:
    if source == 'Fichier local' or not FICHIER.exists():
        st.error(f'Lecture des données impossible : {err}')
        st.stop()
    st.warning('GitHub est inaccessible : affichage du fichier local, peut-être moins récent.')
    df, rejets = charger(str(FICHIER))
if df.empty:
    st.error('Le fichier ne contient aucune observation valide.')
    st.stop()

with st.sidebar:
    st.header('Filtres')
    campagnes = sorted(df.campagne.unique())
    choix_camp = st.multiselect('Campagne de collecte', campagnes, placeholder='Toutes',
        format_func=lambda k: f'Campagne {k} (dès le {df.loc[df.campagne.eq(k), "date"].min():%d/%m/%Y})')
    mini, maxi = df.date.min(), df.date.max()
    dates = st.date_input('Dates', (mini, maxi), min_value=mini, max_value=maxi, format='DD/MM/YYYY')
    tranches = st.multiselect('Tranche horaire (Paris)', TRANCHES, placeholder='Toutes')
    jeux = st.multiselect('Jeu ou catégorie', df.groupby('game_name').viewer_count.sum().sort_values(ascending=False).index, placeholder='Tous')
    langues = st.multiselect('Langue', df.language.value_counts().index, placeholder='Toutes')
    chaines = st.multiselect('Chaîne', sorted(df.user_name.dropna().unique(), key=str.casefold), placeholder='Toutes')

if len(dates) != 2:
    st.info('Choisis une date de fin.')
    st.stop()

# `periode` : tout l'échantillon aux relevés choisis. `sel` : avec en plus les filtres de contenu.
periode = df[df.date.between(*dates)]
if choix_camp:
    periode = periode[periode.campagne.isin(choix_camp)]
if tranches:
    periode = periode[periode.tranche.isin(tranches)]
sel = periode
for colonne, valeurs in [('game_name', jeux), ('language', langues), ('user_name', chaines)]:
    if valeurs:
        sel = sel[sel[colonne].isin(valeurs)]
if sel.empty:
    st.info('Aucune observation ne correspond à ces filtres. Élargis la période ou retire un filtre.')
    st.stop()

releves = periode.groupby('slot').agg(campagne=('campagne', 'first'), heure=('heure', 'first'), date=('date', 'first'), total=('viewer_count', 'sum'))
releves['audience'] = sel.groupby('slot').viewer_count.sum().reindex(releves.index, fill_value=0)

st.caption(f'Dernier relevé : {df.heure.max():%d/%m/%Y à %H:%M} (heure de Paris). '
           'Seuls les streams d\'au moins 1 000 spectateurs sont collectés : ces chiffres ne représentent pas tout Twitch.')
k1, k2, k3, k4, k5 = st.columns(5)
k1.metric('Audience par relevé', nb(releves.audience.mean()), help='Somme des spectateurs des streams sélectionnés, en moyenne sur les relevés.')
k2.metric('Médiane par stream', nb(sel.viewer_count.median()), help='La moitié des observations est au-dessus de cette valeur.')
k3.metric('Chaînes', nb(sel.user_id.nunique()))
k4.metric('Part de l\'audience', nb(100 * releves.audience.sum() / releves.total.sum(), 1) + ' %', help='Poids de la sélection dans toute l\'audience collectée aux mêmes relevés.')
k5.metric('Relevés', nb(len(releves)))

ensemble, gta, facteurs, onglet_chaines, collecte, donnees = st.tabs(
    ['Vue d\'ensemble', 'GTA VI', 'Facteurs d\'audience', 'Chaînes', 'Qualité de la collecte', 'Données'])

with ensemble:
    st.subheader('Audience cumulée par relevé')
    courbes(releves.reset_index(), 'audience', 'Spectateurs')
    g, d = st.columns(2)
    for col, champ, titre in [(g, 'game_name', 'Jeux et catégories'), (d, 'language', 'Langues')]:
        t = (sel.groupby(champ).viewer_count.sum() / len(releves)).nlargest(10).rename('audience').reset_index()
        col.subheader(titre)
        col.altair_chart(barres(t, champ, 'audience', 'Audience moyenne par relevé', horizontal=True))

with gta:
    base = periode[periode.language.isin(langues)] if langues else periode
    st.caption('Cet onglet compare GTA VI au reste : il ignore les filtres de jeu et de chaîne.')
    if base.empty or base.contenu.ne('GTA VI').all():
        st.info('Aucun stream GTA VI dans cette sélection.')
    else:
        p = base.pivot_table(index='slot', columns='contenu', values='viewer_count', aggfunc='sum', fill_value=0).reindex(columns=['GTA VI', 'Autres contenus'], fill_value=0)
        infos = releves.loc[p.index, ['campagne', 'heure', 'date']]
        st.subheader('Audience cumulée')
        courbes(p.join(infos).melt(id_vars=['campagne', 'heure', 'date'], value_vars=['GTA VI', 'Autres contenus'], var_name='contenu', value_name='audience'),
                'audience', 'Spectateurs', serie='contenu')
        st.subheader('Part de GTA VI dans l\'audience')
        courbes(infos.assign(part=100 * p['GTA VI'] / p.sum(axis=1)), 'part', 'Part (%)', maximum=100, suffixe=' %', couleur_ligne=ORANGE)
        st.subheader('Même jour et même heure, à une semaine d\'écart')
        t = comparer_sept_jours(base)
        if t is None:
            st.info('Il faut deux relevés séparés de 7 jours, à 3 heures près, dans la sélection.')
        else:
            st.table(t)
            st.caption('Deux relevés seulement : c\'est un ordre de grandeur, pas une preuve.')
        if base.campagne.nunique() > 1:
            st.subheader('Part de GTA VI par campagne, à tranche horaire égale')
            cles = ['tranche', 'campagne']
            tot = base.groupby(cles, observed=True).viewer_count.sum()
            part = 100 * base[base.contenu.eq('GTA VI')].groupby(cles, observed=True).viewer_count.sum().reindex(tot.index, fill_value=0) / tot
            t = part.unstack().map(lambda v: '–' if pd.isna(v) else nb(v, 1) + ' %')
            st.table(t.rename(columns=lambda k: f'Campagne {k}').rename_axis('Tranche (Paris)'))
            st.caption('– : aucun relevé dans cette tranche.')

with facteurs:
    st.caption('Ces graphiques montrent des associations, pas des causes. Le notebook mesure l\'effet de chaque facteur à autres facteurs égaux (section 4.6).')
    g, d = st.columns(2)
    par_chaine = sel.groupby('user_id').agg(chaine=('user_name', 'last'), followers=('follower_count', 'median'), audience=('viewer_count', 'median'))
    par_chaine = par_chaine[par_chaine.followers > 0]
    g.subheader('Followers et audience')
    if par_chaine.empty:
        g.info('Nombre de followers indisponible.')
    else:
        pts = par_chaine.assign(f=par_chaine.followers.map(nb), a=par_chaine.audience.map(nb))
        g.altair_chart(alt.Chart(pts).mark_circle(size=40, opacity=.4, color=BLEU).encode(
            x=alt.X('followers:Q', scale=alt.Scale(type='log'), title='Followers (échelle log)', axis=alt.Axis(labelExpr=AXE, tickCount=5, labelOverlap=True)),
            y=alt.Y('audience:Q', scale=alt.Scale(type='log', domainMin=SEUIL_VIEWERS), title='Audience médiane (échelle log)', axis=alt.Axis(labelExpr=AXE, values=[1e3, 2e3, 5e3, 1e4, 2e4, 5e4, 1e5, 2e5])),
            tooltip=[alt.Tooltip('chaine:N', title='Chaîne'), alt.Tooltip('f:N', title='Followers'), alt.Tooltip('a:N', title='Audience médiane')]).properties(height=300))
        if len(par_chaine) >= 20:
            g.caption(f'Un point par chaîne. Corrélation de Spearman : {nb(par_chaine.followers.rank().corr(par_chaine.audience.rank()), 2)}.')
        t = par_chaine.assign(taille=pd.cut(par_chaine.followers, [0, 50e3, 250e3, 1e6, np.inf], labels=TAILLES))
        t = t.groupby('taille', observed=True).audience.agg(audience='median', chaînes='size').reset_index()
        d.subheader('Audience selon le nombre de followers')
        d.altair_chart(barres(t, 'taille', 'audience', 'Audience médiane', TAILLES, info='chaînes'))

    h = sel.groupby(['slot', 'tranche'], observed=True).viewer_count.agg(streams='size', mediane='median').reset_index()
    h = h.groupby('tranche', observed=True).agg(streams=('streams', 'median'), mediane=('mediane', 'median'), relevés=('slot', 'size')).reset_index()
    g, d = st.columns(2)
    g.subheader('Nombre de streams selon l\'heure')
    g.altair_chart(barres(h, 'tranche', 'streams', 'Streams par relevé (médiane)', TRANCHES, info='relevés'))
    d.subheader('Audience d\'un stream selon l\'heure')
    d.altair_chart(barres(h, 'tranche', 'mediane', 'Audience médiane', TRANCHES, info='relevés'))

    g, d = st.columns(2)
    for col, champ, titre, ordre in [(g, 'duree', 'Audience selon la durée écoulée', DUREES), (d, 'statut', 'Audience selon le statut', None)]:
        t = sel.groupby(champ, observed=True).viewer_count.agg(audience='median', observations='size').reset_index()
        col.subheader(titre)
        col.altair_chart(barres(t, champ, 'audience', 'Audience médiane', ordre, info='observations'))

with onglet_chaines:
    st.subheader('Classement des chaînes')
    t = sel.sort_values('slot').groupby('user_id').agg(Chaîne=('user_name', 'last'), Langue=('language', 'last'), Statut=('statut', 'last'), Followers=('follower_count', 'last'),
        Relevés=('slot', 'nunique'), Médiane=('viewer_count', 'median'), Maximum=('viewer_count', 'max'), Jeu=('game_name', lambda s: s.mode().iloc[0]))
    t['Médiane'] = t.Médiane.round().astype(int)
    entier = st.column_config.NumberColumn(format='localized')
    st.dataframe(t.sort_values('Médiane', ascending=False).rename(columns={'Médiane': 'Audience médiane', 'Maximum': 'Audience maximale', 'Jeu': 'Jeu le plus observé'}),
        hide_index=True, height=420, column_config={'Followers': entier, 'Audience médiane': entier, 'Audience maximale': entier})
    st.subheader('Historique d\'une chaîne')
    noms = t.sort_values(['Relevés', 'Médiane'], ascending=False).Chaîne.tolist()
    nom = st.selectbox('Chaîne à suivre', noms)
    x = sel[sel.user_name.eq(nom)].sort_values('viewer_count').drop_duplicates('slot', keep='last').sort_values('slot')
    courbes(x, 'viewer_count', 'Spectateurs')
    st.caption('Un relevé sans point signifie que la chaîne était hors ligne, sous 1 000 spectateurs ou exclue par les filtres.')

with collecte:
    st.caption('Cet onglet décrit toute la collecte, sans tenir compte des filtres.')
    tous = df.groupby('slot').agg(campagne=('campagne', 'first'), heure=('heure', 'first'), streams=('stream_id', 'size')).reset_index()
    tous['ecart'] = tous.groupby('campagne').slot.diff().dt.total_seconds() / 3600
    maintenant = pd.Timestamp(datetime.now(timezone.utc))
    age = (maintenant - tous.slot.max()).total_seconds() / 3600
    derniere = tous[tous.campagne.eq(tous.campagne.max())]
    ecoule = (maintenant - derniere.slot.min()).total_seconds() / 3600
    en_cours = ecoule < 7 * 24
    attendus = min(RELEVES_PREVUS, int(max(0, ecoule) // INTERVALLE_PREVU_H) + 1)
    a, b, c, e = st.columns(4)
    a.metric('Âge du dernier relevé', f'{nb(age, 1)} h')
    b.metric(f'Relevés, campagne {derniere.campagne.iloc[0]}', f'{len(derniere)} / {attendus}', help='Relevés obtenus / attendus à ce jour, avec un relevé toutes les 4 heures.')
    c.metric('Followers renseignés', nb(100 * df.follower_count.notna().mean(), 1) + ' %')
    e.metric('Lignes rejetées', nb(rejets))
    if not en_cours:
        st.info('Aucune campagne en cours : la dernière a atteint ses 7 jours.')
    elif age > 24:
        st.error('Aucun relevé depuis plus de 24 heures. Vérifie l\'onglet Actions de GitHub, puis lance « Run workflow ».')
    elif age > 8:
        st.warning('Aucun relevé depuis plus de 8 heures. GitHub retarde souvent les exécutions : un lancement manuel comble le trou.')
    else:
        st.success('La collecte est à jour.')
    t = tous.groupby('campagne').agg(Début=('heure', 'min'), Fin=('heure', 'max'), Relevés=('slot', 'size'), median=('ecart', 'median'), maxi=('ecart', 'max'), streams=('streams', 'median')).reset_index()
    for col in ['Début', 'Fin']:
        t[col] = t[col].dt.strftime('%d/%m/%Y %H:%M')
    for col in ['median', 'maxi']:
        t[col] = t[col].map(lambda v: '–' if pd.isna(v) else nb(v, 1) + ' h')
    t['streams'] = t.streams.map(nb)
    t['campagne'] = t.campagne.map('Campagne {}'.format)
    st.table(t.set_index('campagne').rename_axis(' ').rename(columns={'median': 'Écart médian', 'maxi': 'Plus long trou', 'streams': 'Streams par relevé (médiane)'}))
    st.subheader('Temps écoulé entre deux relevés')
    z = tous.dropna(subset='ecart').assign(fin=lambda q: q.heure.dt.strftime('%d/%m/%Y %H:%M'), txt=lambda q: q.ecart.map(lambda v: nb(v, 1) + ' h'))
    if not z.empty:
        bar = alt.Chart(z).mark_bar(color=BLEU, cornerRadiusEnd=4).encode(
            x=alt.X('fin:O', sort=None, title='Relevé (heure de Paris)', axis=alt.Axis(labels=False, ticks=False)), y=alt.Y('ecart:Q', title='Heures'),
            tooltip=[alt.Tooltip('fin:N', title='Relevé'), alt.Tooltip('txt:N', title='Écart')])
        cible = alt.Chart(pd.DataFrame({'y': [INTERVALLE_PREVU_H]})).mark_rule(color='gray', strokeWidth=2).encode(y='y:Q')
        st.altair_chart((bar + cible).properties(height=260))
        st.caption(f'Trait gris : écart prévu de {INTERVALLE_PREVU_H} heures.')

with donnees:
    st.subheader('Observations sélectionnées')
    export = sel[['heure', 'campagne', 'user_name', 'game_name', 'language', 'statut', 'viewer_count', 'follower_count', 'stream_duration_minutes', 'title']].rename(columns={
        'heure': 'releve_paris', 'user_name': 'chaine', 'game_name': 'jeu', 'language': 'langue', 'viewer_count': 'spectateurs',
        'follower_count': 'followers', 'stream_duration_minutes': 'duree_min', 'title': 'titre'}).sort_values(['releve_paris', 'spectateurs'], ascending=False)
    st.download_button(f'Télécharger les {nb(len(export))} lignes (CSV)', export.to_csv(index=False).encode('utf-8-sig'), 'twitch_selection.csv', 'text/csv')
    st.dataframe(export, hide_index=True, height=480)
