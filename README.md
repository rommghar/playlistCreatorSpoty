# playlistCreatorSpoty

Script de Python para crear o actualizar playlists de Spotify a partir de un archivo de texto.

Cada canción se escribe en el formato `Artista - Canción`. El script busca las canciones, evita duplicados y solo agrega sugerencias no exactas si las confirmás.

## Requisitos

- Python 3.8 o superior.
- Una cuenta de Spotify.
- Una aplicación creada en el [Spotify Developer Dashboard](https://developer.spotify.com/dashboard).

No requiere dependencias externas: usa únicamente la biblioteca estándar de Python.

## Configuración

1. En el dashboard de Spotify, creá una aplicación y agregá esta Redirect URI:

   ```
   http://127.0.0.1:8888/callback
   ```

2. En la carpeta del proyecto, creá el archivo `.env.spotify`:

   ```env
   CLIENT_ID="tu_client_id_de_spotify"
   ```

   El `CLIENT_ID` se encuentra en la configuración de tu aplicación de Spotify. No hace falta usar un `CLIENT_SECRET`.

3. Creá un archivo de canciones, por ejemplo `mi-lista.txt`:

   ```text
   Johnny Cash - Folsom Prison Blues
   Dolly Parton - Jolene
   Willie Nelson - Always On My Mind
   ```

En la primera ejecución se abrirá el navegador para autorizar la aplicación. El token se guarda localmente en `.spotify_token.json` y se renueva automáticamente cuando es posible.

## Uso

Crear una playlist nueva:

```bash
python3 create_spotify_playlist.py "Country para manejar" mi-lista.txt
```

Actualizar una playlist existente por nombre:

```bash
python3 create_spotify_playlist.py mi-lista.txt --playlist "Country para manejar"
```

También se puede indicar la playlist con su URL, URI o ID:

```bash
python3 create_spotify_playlist.py mi-lista.txt \
  --playlist "https://open.spotify.com/playlist/ID_DE_LA_PLAYLIST"
```

Si hay varias playlists con el mismo nombre, el script muestra las opciones y pide seleccionar una. La búsqueda por nombre es exacta, sin distinguir mayúsculas/minúsculas ni espacios al principio o final.

Para revisar el resultado sin crear ni modificar nada:

```bash
python3 create_spotify_playlist.py mi-lista.txt \
  --playlist "Country para manejar" --dry-run
```

Exportar una playlist a un TXT para compartirla (cada línea queda en formato
`Artista - Canción` y puede usarse luego como archivo de entrada):

```bash
python3 create_spotify_playlist.py \
  --export "Country para manejar" \
  --output country-para-compartir.txt
```

`--export` también acepta una URL, URI o ID de playlist. Si no se indica
`--output`, crea `playlist-export.txt` en la carpeta actual. Los episodios u
otros ítems que no sean canciones se omiten del archivo.

## Coincidencias y duplicados

- Una coincidencia exacta se agrega automáticamente.
- Si Spotify solo devuelve una sugerencia parecida, se muestra y pregunta `Add this suggestion? [y/N]`. Solo `Y` la agrega; `N` o Enter la omiten.
- Si no se encuentra ningún resultado, la canción queda marcada como faltante.
- No se agregan canciones duplicadas dentro del archivo ni canciones que ya estén en la playlist de destino.

Las playlists nuevas se crean como privadas.

## Archivos locales

Los archivos `.env.spotify` y `.spotify_token.json` contienen información local de autenticación. No deberían subirse al repositorio.
