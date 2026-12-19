
from dataclasses import dataclass
from dataclasses import field
import os, sys, subprocess, shlex, re, shutil
from pprint import pprint
import json
import posixpath
import math
import httpx
import itertools
from itertools import permutations 
from pathvalidate import sanitize_filename
import myx_utilities
import myx_audible
import myx_mam
import myx_hints
import myx_names
import copy
import html
from thefuzz import fuzz

#Module variables
authMode="login"
verbose=False

#Accepting a MAM torrent not marked my_snatched (Config/mam/accept_unsnatched, MAMBook.pickUnsnatched)
MAM_TITLE_MIN = 90      # token-sort ratio for the main titles, and for the subtitles when both have one
MAM_MAX_TITLE = 200     # untrusted titles (id3, MAM rows) are cut before the title regexes run
_SUBTITLE_SPLIT = re.compile(r"\s*:\s*|\s+[-\u2013\u2014]\s+")
_SERIES_POSITION = re.compile(r"\bbook\s*\d+(?:\.\d+)?\b", re.IGNORECASE)
# a subtitle that only MAM has and that names a bundle or a part, not this book ("Dune: The Complete Saga",
# "Dune: Part One"); checked on the raw subtitle, before noise words such as "complete" are removed
_BUNDLE_WORDS = re.compile(r"\b(?:complete|saga|collection|box\s*set|boxed|omnibus|trilogy|series|books|volumes?|"
                           r"vol|bundle|part|chapter|episode|season)\b", re.IGNORECASE)
# numbers that tell volumes apart, written out or as roman numerals ("Volume II", "Part One")
_NUMBER_WORDS = {w: str(n) for n, w in enumerate(
    "zero one two three four five six seven eight nine ten eleven twelve thirteen fourteen fifteen sixteen seventeen "
    "eighteen nineteen twenty".split())}
_NUMBER_WORDS.update({w: str(n) for n, w in enumerate(
    "_ i ii iii iv v vi vii viii ix x xi xii xiii xiv xv xvi xvii xviii xix xx".split()) if n})
_EDITION = re.compile(r"(?<!un)\babridged\b|\bdramati[sz]ed\b|\bdramati[sz]ation\b|\bgraphic\s?audio\b|\bfull\s?cast\b",
                      re.IGNORECASE)
_NUMBER_WORDS.update({"first": "1", "second": "2", "third": "3", "fourth": "4", "fifth": "5"})


def _titleWords(text):
    """Lower-case words for comparing titles: HTML entities decoded (MAM rows carry &#039; and &amp;), accents and
    apostrophes removed ("Ender's" = "Enders", "Shōgun" = "Shogun"), noise words (Unabridged, m4b, ...) and other
    punctuation removed."""
    t = html.unescape(str(text or "")).replace("&", " and ")
    t = myx_utilities.strip_accents(re.sub(r"['\u2019]", "", t))
    t = myx_names.NOISE_WORD.sub(" ", t)
    return " ".join(re.sub(r"[^\w\s]|_", " ", t).lower().split())


def _numbers(words):
    """The numbers in a _titleWords string: digits, number words and roman numerals ("i" counts: "Volume I")."""
    return sorted(w if w.isdigit() else _NUMBER_WORDS[w] for w in words.split() if w.isdigit() or w in _NUMBER_WORDS)


def _clip(title):
    """html-unescaped, whitespace collapsed and cut to 2 x MAM_MAX_TITLE: id3 tags and MAM rows are untrusted,
    and the title regexes are only linear on bounded, collapsed input."""
    return " ".join(html.unescape(str(title or ""))[:MAM_MAX_TITLE * 4].split())[:MAM_MAX_TITLE * 2]


def _edition(title):
    """Markers of a different production of the same title: abridged (not unabridged), dramatised, GraphicAudio."""
    return sorted(set(m.lower().replace(" ", "")[:6] for m in _EDITION.findall(title)))


def _titleParts(title):
    """(main title, subtitle, raw subtitle): the first two as _titleWords with "Book N" series positions dropped and a
    "a novel" style subtitle emptied; the raw subtitle only html-unescaped."""
    t = _clip(title)
    t = re.sub(r"\s*\((?:un)?abridged\)", "", t, flags=re.IGNORECASE)
    parts = _SUBTITLE_SPLIT.split(t, maxsplit=1)
    raw = parts[1] if len(parts) > 1 else ""
    main = _titleWords(_SERIES_POSITION.sub(" ", parts[0]))
    sub = _titleWords(_SERIES_POSITION.sub(" ", raw))
    if myx_names.SUBTITLE_NOISE.match(sub):
        sub, raw = "", ""
    return main, sub, raw


def sameMamTitle(ours, theirs, series=()):
    """The title check for an unsnatched MAM row (pickUnsnatched): the same book, not a sibling volume, a box set or another part.
    Main titles must agree (token-sort ratio >= MAM_TITLE_MIN) and carry the same numbers, also written out
    or in roman numerals ("Part 1" is not "Part 2", "Volume II" is not "Volume I"); when both have a subtitle those
    must agree too ("Cradle: Unsouled" is not "Cradle: Soulsmith"); a subtitle only we have is refused ("Thrawn:
    Treason" is not "Thrawn"); one only MAM has is accepted only when it is the name of the candidate's own series
    (`series`, from MAM's series_info) and names no bundle or part: "Leviathan Wakes: The Expanse, Book 1" in series
    The Expanse yes; "Dune: The Complete Saga", "Dune: Part One", "Mistborn: Secret History" no."""
    om, osub, _ = _titleParts(ours)
    tm, tsub, traw = _titleParts(theirs)
    if not om or not tm or fuzz.token_sort_ratio(om, tm) < MAM_TITLE_MIN:
        return False
    # "Book 2" is not "Book 3" (the positions are dropped from the words compared below), and an abridged, dramatised
    # or GraphicAudio production is not the plain one
    position = seriesPosition
    if position(ours) != position(theirs) and position(ours) and position(theirs):
        return False
    if _edition(_clip(ours)) != _edition(_clip(theirs)):
        return False
    if _numbers(f"{om} {osub}") != _numbers(f"{tm} {tsub}"):
        return False
    if osub and tsub:
        return fuzz.token_sort_ratio(osub, tsub) >= MAM_TITLE_MIN
    if osub:
        return False
    if _BUNDLE_WORDS.search(traw):          # also when noise-word removal left nothing ("Dune: Complete")
        return False
    if not tsub:
        return True
    names = [_titleWords(_clip(n)) for n in series or ()]
    return any(n and fuzz.token_set_ratio(n, tsub) >= MAM_TITLE_MIN for n in names)


def _num(part):
    """A series part as a comparable string: "01", "1.0" and 1 are all "1"; "" when there is none."""
    try:
        return format(float(str(part).strip()), "g") if str(part).strip() else ""
    except ValueError:
        return str(part).strip().lower()


def seriesPosition(title):
    """The "Book N" numbers written in a title, as a sorted list of _num strings."""
    return sorted(_num(n) for n in re.findall(r"\d+(?:\.\d+)?", " ".join(_SERIES_POSITION.findall(_clip(title)))))


def samePosition(ours, theirs):
    """Series position check for an unsnatched MAM row (pickUnsnatched), between two Books: a "Book N" written in one
    title must be matched by the other's title or, failing that, by one of its series parts; when the other side has
    no position at all, the row is refused ("Mother of Learning, Book 2" is not a row "Mother of Learning" that MAM
    files as part 3, nor one with no part)."""
    def positions(b):
        return set(seriesPosition(b.title)), {_num(s.part) for s in b.series if _num(s.part)}
    ot, op = positions(ours)
    tt, tp = positions(theirs)
    if ot and not tt:
        return bool(ot & tp)
    if tt and not ot:
        return bool(tt & op)
    return True     # both titles carry positions (sameMamTitle compared them) or neither does


def _oneLine(text):
    """An untrusted field (id3 tag, MAM row) for a one-line message: whitespace and control characters collapsed."""
    return " ".join("".join(c if c.isprintable() else " " for c in str(text or "")).split())[:MAM_MAX_TITLE]


#Author and Narrator Classes
@dataclass
class Contributor:
    name:str
    #books:list[int]= field(default_factory=list)


def contributors(names, clean=None):
    """Contributors for the given names, skipping any that are empty once cleansed. An empty `composer` tag, a
    blank `artist` or a stray comma ("A, , B") used to become Contributor(""); getList then emitted `""` and
    Audible answered a search with narrator=`""` with nothing. `clean` is applied to each name first (removeGA
    for authors, say); the kept name is otherwise left as it was."""
    people = []
    for name in names:
        name = "" if name is None else str(name)
        if clean is not None:
            name = clean(name)
        if myx_utilities.cleanseAuthor(name).strip():
            people.append(Contributor(name))
    return people

#target_path template for a book in a series whose part is unknown (Config/target_path/in_series_no_part)
IN_SERIES_NO_PART = "{author}/{series}/{series} - {title}"


#Series Class
@dataclass
class Series:
    name:str=""
    part:str=""
    separator:str=""

    def __post_init__(self):
        # Audible omits `sequence` or sends null for an unnumbered series entry; MAM may send the part as an
        # int. Either must be an empty/string part so getSeriesPart and in_series_no_part do not crash or
        # file the book as "Series #None - Title".
        self.part = "" if self.part is None else str(self.part)

    def getSeriesPart(self):
        if (len(self.part.strip()) > 0):
            return f"{self.name} {self.separator}{str(self.part)}"
        else:
            return self.name

#Book Class
@dataclass
class Book:
    asin:str=""
    title:str=""
    subtitle:str=""
    publisher:str=""
    length:int=0
    duration:float=0
    matchRate=0
    language:str="english"
    snatched:bool=False
    description:str=""
    publishYear:str=""
    releaseDate:str=""
    series:list[Series]= field(default_factory=list)
    authors:list[Contributor]= field(default_factory=list)
    narrators:list[Contributor]= field(default_factory=list)
    files:list[str]= field(default_factory=list)
    genres:list[str]= field(default_factory=list)
    tags:list[str]= field(default_factory=list)
    metadata={}

    def addFiles(self, file):
        self.files.append(file)

    def getFullTitle(self, field="subtitle"):
        title=""
        if field == "series":
            if (len(self.series) > 0):
                title= self.title + ": " + self.series[0].getSeriesPart()
        else:
            title=self.title + ": " + self.subtitle
        
        return title
    
    def getCleanTitle(self):
        #remove author
        title = self.title
        for author in self.authors:
            title = re.sub (f"{re.escape(author.name)}", "", title, flags=re.IGNORECASE)

        # #remove series
        for s in self.series:
            title = re.sub (f"{re.escape(s.name)}", "", title, flags=re.IGNORECASE)

        #Remove the rest
        title = myx_utilities.cleanseTitle(title, True, True)
        
        return title
    
    def getAuthors(self, delimiter=",", encloser="", stripaccents=True):
        if len(self.authors):
            return myx_utilities.getList(self.authors, delimiter, encloser, stripaccents=True)
        else:
            return ""
    
    def getSeries(self, delimiter=",", encloser="", stripaccents=True):
        if len(self.series):
            return myx_utilities.getList(self.series, delimiter, encloser, stripaccents=True)
        else:
            return ""
    
    def getNarrators(self, delimiter=",", encloser="", stripaccents=True):
        if len(self.narrators):
            return myx_utilities.getList(self.narrators, delimiter, encloser, stripaccents=True) 
        else:
            return ""
    
    def getSeriesParts(self, delimiter=",", encloser="", stripaccents=True):
        #the name is cleansed like a contributor (as upstream did); the part is kept as is, so that a decimal
        #part such as 17.5 is logged as 17.5 and not as "17 5"
        seriesparts = []
        for s in self.series:
            if len(s.name.strip()):
                text = " ".join(f"{myx_utilities.cleanseAuthor(s.name)} {s.separator}{s.part}".split())
                seriesparts.append(f"{encloser}{text}{encloser}")
        return delimiter.join(seriesparts)
    
    def setAuthors(self, authors):
        #Given a csv of authors, convert it to a list
        if len(authors.strip()):
            self.authors.extend(contributors(authors.split(",")))

    def setNarrators(self, narrators):
        #Given a csv of authors, convert it to a list
        if len(narrators.strip()):
            self.narrators.extend(contributors(narrators.split(",")))

    def setSeries(self, series):
        #Given a csv of authors, convert it to a list
        #print (f"Parsing series {series}")
        if len(series.strip()):
            for s in list([series]):
                p = s.split("#")
                #print (f"Series: {s}\nSplit: {p}")
                if len(p) > 1: 
                    self.series.append(Series(str(p[0]).strip(), str(p[1]).strip()))
                else:
                    self.series.append(Series(str(p[0]).strip(), ""))
            
    def setSeriesFromLog(self, series, seriesparts):
        """Rebuild the series from a run-log row. The log writes the names in `series` and "Name part" in
        `seriesparts` without a `#`, so the part can only be told from a name that itself ends in a number
        ("Area 51") with the names at hand. Without names (a hand-written row) fall back to `Name #part`."""
        names = [n.strip() for n in str(series or "").split(",") if n.strip()]
        parts = [p.strip() for p in str(seriesparts or "").split(",") if p.strip()]
        if not names:
            return self.setSeries(str(seriesparts or ""))
        #`series` went through cleanseSeries, `seriesparts` through cleanseAuthor: compare both the same way
        norm = lambda text: myx_utilities.cleanseAuthor(myx_utilities.cleanseSeries(text))       # noqa: E731
        for name in names:
            key = norm(name)
            part = ""
            for p in parts:
                q = norm(p)
                if q == key:
                    break
                if q.startswith(key + " ") or q.startswith(key + "#"):
                    part = q[len(key):].strip().lstrip("#").strip()
                    m = re.fullmatch(r"(\d+) (\d+)", part)          # "17 5": a decimal part logged before the fix
                    if m:
                        part = f"{m.group(1)}.{m.group(2)}"
                    break
            self.series.append(Series(name, part))

    def getDictionary(self, book, ns=""):
        book[f"{ns}matchRate"]=self.matchRate
        book[f"{ns}asin"]=self.asin
        book[f"{ns}title"]=self.title
        book[f"{ns}subtitle"]=self.subtitle
        book[f"{ns}publisher"]=self.publisher
        book[f"{ns}length"]=self.length
        book[f"{ns}duration"]=self.duration
        book[f"{ns}series"]=self.getSeries()
        book[f"{ns}authors"]=self.getAuthors()
        book[f"{ns}narrators"]=self.getNarrators()
        book[f"{ns}seriesparts"]=self.getSeriesParts()
        book[f"{ns}language"]=self.language
        return book  
    
    def init(self):
        self.asin=""
        self.title=""
        self.subtitle=""
        self.publisher=""
        self.duration=""
        self.series=[]
        self.authors=[]
        self.narrators=[]

    def getAllButTitle(self):
        book={}
        book=self.getDictionary(book)
        book["title"]=""
        return book
    
    def createOPF(self, path):
        #creates an OPF file for this book at the specified path
        myx_utilities.createOPF(self, path)

    def initMetadataJSON(self, path):
        print (f"Creating a metadata.json file in {path}")
        myx_utilities.initMetadataJSON(self, path)

          
#Book File Class
@dataclass
class BookFile:
    file:posixpath
    fullPath:str
    sourcePath:str
    mediaPath:str
    isMatched:bool=False
    isHardlinked:bool=False
    audibleMatch:Book=None
    ffprobeBook:Book=None
    audibleMatches:list[Book]= field(default_factory=list)

    def getExtension(self):
        return os.path.splitext(self.file)[1].replace(".","")

    def hasNoParentFolder(self):
        return (len(self.getParentFolder())==0)
    
    def getParentFolder(self):
        parent = myx_utilities.getParentFolder(self.file, self.sourcePath)
        return parent

    def getFileName(self):
        return os.path.basename(self.file)

    def __probe_file__ (self):
        #ffprobe -loglevel error -show_entries format_tags=artist,album,title,series,part,series-part,isbn,asin,audible_asin,composer -of default=noprint_wrappers=1:nokey=0 -print_format compact "$file")
        cmnd = ['ffprobe','-loglevel','error','-show_entries','format_tags:format=duration', '-of', 'default=noprint_wrappers=1:nokey=0', '-print_format', 'json', self.fullPath]
        p = subprocess.Popen(cmnd, stdout=subprocess.PIPE, stderr=subprocess.PIPE)
        out, err =  p.communicate()
        #pprint(json.loads(out))
        return json.loads(out)

    def ffprobe(self, parent):
        #ffprobe the file
        duration=0
        try:
            r = self.__probe_file__()
            duration = float(r["format"]["duration"])
            metadata= r["format"]["tags"]
        except Exception as e:
            metadata=dict()
            #print (f"ffprobe failed on {self.file}: {e}")

        #parse and create a book object
        # format|tag:title=In the Likely Event (Unabridged)|tag:artist=Rebecca Yarros|tag:album=In the Likely Event (Unabridged)|tag:AUDIBLE_ASIN=B0BXM2N523
        #{'format': {'tags': {'title': 'MatchUp', 'artist': 'Lee Child - editor, Val McDermid, Charlaine Harris, John Sandford, Kathy Reichs', 'composer': 'Laura Benanti, Dennis Boutsikaris, Gerard Doyle, Linda Emond, January LaVoy, Robert Petkoff, Lee Child', 'album': 'MatchUp'}}}
        book=Book()
        # Keep all identifier evidence for strict handoffs, including contradictory tags.
        self.taggedAsins = {str(v).strip().upper() for k, v in metadata.items()
                            if k.casefold() in ("audible_asin", "asin") and myx_hints.isAsin(v)}
        if 'AUDIBLE_ASIN' in metadata: book.asin=metadata["AUDIBLE_ASIN"]
        if 'title' in metadata: book.title=metadata["title"]
        if 'subtitle' in metadata: book.subtitle=metadata["subtitle"]
        #series and part, if provided
        if (('SERIES' in metadata) and ('PART' in metadata)): 
            book.series.append(Series(metadata["SERIES"],metadata["PART"]))
        #parse album, assume it's a series
        if 'album' in metadata: book.series.append(Series(metadata["album"],""))
        #parse authors
        if 'artist' in metadata: 
            #remove everything in parentheses firstm before parsing
            artist = re.sub(r"\(.+\)", "", metadata["artist"], flags=re.IGNORECASE)
            book.authors.extend(contributors(artist.split(","), myx_utilities.removeGA))
        #parse narrators
        if 'composer' in metadata: 
            composer = re.sub(r"\(.+\)", "", metadata["composer"], flags=re.IGNORECASE)
            book.narrators.extend(contributors(composer.split(",")))
        #duration in minutes
        book.duration = duration
        
        #return a book object created from  ffprobe
        self.ffprobeBook=book

        return book
    
    def hardlinkFile(self, source, target):

        #check if the target path exists
        if (not os.path.exists(target)):
            #make dir path
            print (f"\tCreating target directory: {target} ")
            os.makedirs(target, exist_ok=True)
        
        #check if the file already exists in the target directory
        filename=os.path.join(target, sanitize_filename(os.path.basename(source).split(os.sep)[-1]))
        if (not os.path.exists(filename)):
            try:
                #print (f"Hardlinking {source} to {filename}")
                os.link(source, filename)
                self.isHardlinked=True
            except Exception as e:
                print (f"\tFailed due to {e}")
        else:
            print (f"\tSkipped : {filename} exists")
                
        return self.isHardlinked
    
    def copyFile(self, source, target):

        #check if the target path exists
        if (not os.path.exists(target)):
            #make dir path
            print (f"\tCreating target directory: {target} ")
            os.makedirs(target, exist_ok=True)
        
        #check if the file already exists in the target directory
        filename=os.path.join(target, sanitize_filename(os.path.basename(source).split(os.sep)[-1]))
        if (not os.path.exists(filename)):
            try:
                #print (f"Copying {source} to {filename}")
                shutil.copy2 (source, filename)                  
                self.isHardlinked=True
            except Exception as e:
                print (f"\tFailed due to {e}")
        else:
            print (f"\tSkipped : {filename} exists")
                
        return self.isHardlinked

    def getConfigTargetPath(self, cfg, book):
        #Config
        media_path = self.mediaPath
        multi_author = cfg.get("Config/target_path/multi_author")
        in_series = cfg.get("Config/target_path/in_series")
        no_series = cfg.get("Config/target_path/no_series")
        in_series_no_part = cfg.get("Config/target_path/in_series_no_part") or IN_SERIES_NO_PART
        disc_folder = cfg.get("Config/target_path/disc_folder")

        if (book is not None):
            #Get primary author
            if ((book.authors is not None) and (len(book.authors) == 0)):
                author="Unknown"
            elif ((book.authors is not None) and (len(book.authors) > 1) and (multi_author is not None)):
                    match multi_author:
                        case "{first_author}": 
                            author=book.authors[0].name  
                        
                        case "{authors}":
                            author=book.getAuthors()

                        case _: 
                            author=multi_author
            else:
                author=book.authors[0].name

            #standardize author name (replace . with space, and then make sure that there's only single space)
            if len(author):
                author=myx_utilities.cleanseAuthor(author)

            #Get primary narrator
            if ((book.narrators is not None) and (len(book.narrators) == 1)):
                narrator=book.getNarrators()
            else:
                narrator=""

            #is this a MultiCd file? Walk past codec/bitrate wrappers under a disc
            #(cd1/MP3/01.mp3, cd1/MP3/64k/01.mp3) so two grouped discs with the same
            #track names are not filed into one flat folder.
            disc = myx_names.discFolderFromPath(self.file) or self.getParentFolder()
            if (not myx_utilities.isMultiCD(disc)):
                disc = ""

            #Does this book belong in a series - only take the first series?
            series=""
            part=""
            if (len(book.series) > 0):
                series = f"{myx_utilities.cleanseSeries(book.series[0].name)}"
                part = str(book.series[0].part)

            title = f"{myx_utilities.cleanseTitle(book.title)}"

            tokens = {}
            tokens["author"] = sanitize_filename(author)
            tokens["series"] = sanitize_filename(series)
            tokens["part"] = sanitize_filename(part)
            tokens["title"] = sanitize_filename(book.title)
            tokens["cleanTitle"] = sanitize_filename(title)
            tokens["disc"] = sanitize_filename(disc)

            if len(narrator):
                tokens["narrator"] = f"{{{sanitize_filename(narrator)}}}"
                tokens["narrators"] = f"{{{sanitize_filename(narrator)}}}"
            else:
                tokens["narrator"] = ""
                tokens["narrators"] = ""

            sPath = ""
            if len(book.series):
                #a series entry without a part (a novella collection, a companion) would render "{part}" empty and
                #leave "Series # - Title" behind (upstream #27): such books use in_series_no_part instead
                template = in_series if len(tokens["part"]) else in_series_no_part
                x = template.format (**tokens)
                #use in_series format
                for p in x.split ("/"):
                    sPath=os.path.join (sPath, myx_utilities.pathComponent(p))
            else:
                y = no_series.format (**tokens)
                #use no_series format
                for p in y.split ("/"):
                    sPath=os.path.join (sPath, myx_utilities.pathComponent(p))

            #add disc for multidisc
            if len(disc):
                z = disc_folder.format (**tokens)
                for p in z.split ("/"):
                    sPath=os.path.join(sPath, myx_utilities.pathComponent(p))

            #every component above went through pathComponent, so this cannot trip on metadata alone; it is the
            #last line of defence (a folder already in the library that is a symlink to somewhere outside it).
            return myx_utilities.assertUnderRoot(os.path.join(media_path, sPath), [media_path])
    
    def getTargetPaths(self, book, cfg):
        return self.getConfigTargetPath(cfg, book)
    
    def getLogRecord(self, bookMatch:Book, cfg):
        #returns a dictionary of the record that gets logged
        book={
            "file":self.fullPath,
            "isMatched": self.isMatched,
            "isHardLinked": self.isHardlinked,
        }

        book=bookMatch.getDictionary(book)

        if cfg.get("Config/metadata") != "log":
            book["paths"]=self.getConfigTargetPath(cfg, bookMatch)

        return book
    
@dataclass
class MAMBook:
    name:str
    files:list= field(default_factory=list) 
    ffprobeBook:Book=None
    bestAudibleMatch:Book=None 
    bestMAMMatch:Book=None
    mamMatches:list[Book]= field(default_factory=list)    
    audibleMatches:list[Book]= field(default_factory=list)  
    isSingleFile:bool=False
    isMultiFileBook:bool=False
    isMultiBookCollection:bool=False
    metadata:str="id3"
    metadataBook:Book=None
    paths:str=""
    isMatched:bool=False
    mamCount:int=-1
    mamIDs:list[str]= field(default_factory=list)
    pinnedAsin:str=""
    hint:dict=None
    hintKey:str=None
    parsedName:dict=None
    refresh:bool=False
    matchAttempt:str=""
    mamAttempt:str=""

    def getRunTimeLength(self):
        #add all the duration of the files in the book, and convert into minutes
        duration:float=0
        for f in self.files:
            try:
                duration += float(f.ffprobeBook.duration or 0)
            except (TypeError, ValueError):
                pass

        return math.floor(duration/60)

    def applyHints(self, cfg):
        """Attach the --hints entry for this release (by name, release folder path or any file path)."""
        hints = myx_hints.getHints(cfg)
        key = myx_hints.findHintKey(hints, self.name, [f.fullPath for f in self.files],
                                    root=self.files[0].sourcePath if self.files else None)
        hint = None if key is None else myx_hints.findHint(hints, key)
        if hint:
            self.hint = hint
            self.hintKey = key
            if hint.get("asin"):
                self.pinnedAsin = hint["asin"]
            if hint.get("refresh"):
                self.refresh = True
            print(f"Applying handoff for {self.name}" if "handoff" in hint else f"Applying hint for {self.name}: {hint}")
        return hint

    def getExpectedDuration(self):
        """Expected runtime in minutes: the hint's duration_min, else the files' total duration; 0 if unknown."""
        if self.hint and self.hint.get("duration_min"):
            return float(self.hint["duration_min"])
        return float(self.getRunTimeLength())

    def getParsedName(self, book, cfg):
        """Parse the release name once per book (Author - Title, Title [ASIN], ...); None when disabled."""
        if not bool(cfg.get("Config/flags/parse_names", 1)):
            return None
        if self.parsedName is None:
            src = self.files[0].sourcePath if self.files else ""
            relName = myx_names.releaseNameForBook(self.files, src, self.name)
            known = [a.name for a in book.authors] if book is not None else []
            self.parsedName = myx_names.parseReleaseName(relName, known_authors=known,
                                                          file_name=self.files[0].getFileName() if self.files else None)
        return self.parsedName

    def applyParsedName(self, book, cfg):
        """Return (searchBook, applied) where searchBook is a copy of `book` with junk/empty title, authors
        and asin replaced from the parsed release name. `applied` lists what was replaced."""
        parsed = self.getParsedName(book, cfg)
        applied = []
        if parsed is None or book is None:
            return book, applied
        if self.hint and (self.hint.get("title") or self.hint.get("authors")):
            return book, applied                      # hints take precedence over the release name
        searchBook = book
        relName = parsed.get("source") or self.name
        if parsed["title"] and myx_names.isJunkTitle(book.title, relName) and \
                myx_utilities.cleanseTitle(parsed["title"]).lower() != myx_utilities.cleanseTitle(book.title).lower():
            searchBook = copy.copy(searchBook)
            searchBook.title = parsed["title"]
            applied.append("title")
        if parsed["authors"] and myx_names.isJunkAuthors(book.authors):
            if searchBook is book:
                searchBook = copy.copy(searchBook)
            searchBook.authors = contributors(parsed["authors"])
            applied.append("authors")
        if parsed["asin"] and not (book.asin or "").strip() and myx_names.isJunkTitle(book.title, relName):
            # filename ASINs are only for untagged/junk-title files. A usable id3 title must not be
            # redirected by a leftover or wrong ASIN in the release name: requireTitle is False when
            # title was not replaced, so a same-author different book would pass the author gate.
            if searchBook is book:
                searchBook = copy.copy(searchBook)
            searchBook.asin = parsed["asin"]
            applied.append("asin")
        if applied and not getattr(self, "_parsedAnnounced", False):
            #only books whose tags needed help get these lines: good-tag books keep upstream's output verbatim
            self._parsedAnnounced = True
            print(f"Parsed release name {relName!r}: title:{parsed['title']!r} authors:{parsed['authors']} series:{parsed['series']!r} part:{parsed['part']!r} asin:{parsed['asin']!r}")
            print(f"Using parsed release name for {', '.join(applied)}")
        return searchBook, applied

    def searchBookFromHint(self, book):
        """A copy of `book` with the hint's title/authors substituted for the Audible search (the original,
        which is what gets logged as id3-*, is left untouched)."""
        if not self.hint or not (self.hint.get("title") or self.hint.get("authors")):
            return book
        searchBook = copy.copy(book)
        if self.hint.get("title"):
            searchBook.title = self.hint["title"]
        if self.hint.get("authors"):
            searchBook.authors = contributors(self.hint["authors"])
        return searchBook

    def _handoffMatches(self, job):
        """Require the complete group and reject conflicting metadata on any track."""
        observed = {}
        for f in self.files:
            tagged = getattr(f, "taggedAsins", set())
            asin = getattr(f.ffprobeBook, "asin", "")
            if tagged - {job["asin"]} or (myx_hints.isAsin(asin) and asin.strip().upper() != job["asin"]):
                return False
            try:
                duration = float(getattr(f.ffprobeBook, "duration", 0) or 0)
                if not math.isfinite(duration) or duration <= 0:
                    return False
                if os.path.realpath(f.fullPath) != f.fullPath or not os.path.isfile(f.fullPath):
                    return False
                observed[f.fullPath] = os.path.getsize(f.fullPath)
            except (OSError, TypeError, ValueError):
                return False
        return len(observed) == len(self.files) and observed == job["files"]

    def acceptPinnedAsin(self, client, cfg, book, language, *, strict=False):
        """Fetch the pinned ASIN and accept it as the match if Audible returns a usable product.
        Returns the Book or None. A strict handoff stays unmatched on refusal."""
        verbose = bool(cfg.get("Config/flags/verbose"))
        fuzzy_match = cfg.get("Config/fuzzy_match")
        maxDelta = float(cfg.get("Config/pin_max_runtime_delta_min", 0) or 0)
        maxPct = float(cfg.get("Config/pin_max_runtime_delta_pct", 0) or 0)
        narratorVeto = bool(cfg.get("Config/pin_narrator_veto", 0))
        print(f"Using pinned ASIN {self.pinnedAsin} for {self.name}")
        products = myx_audible.getAudibleBook(client, cfg, asin=self.pinnedAsin, language=language, refresh=self.refresh)
        self.audibleMatches = products or []
        if verbose:
            print(f"Found {len(self.audibleMatches)} Audible match(es)\n\n")
        refused = []
        for product in self.audibleMatches:
            abook = myx_audible.product2Book(product)
            if not abook.title:
                print(f"\tIgnoring Audible result {abook.asin} without a title (incomplete catalog entry)")
                continue
            expected = self.getExpectedDuration()
            delta = myx_hints.durationDelta(expected, abook.length)
            if strict and (abook.asin != self.pinnedAsin or delta is None or not math.isfinite(delta)):
                refused.append("edition or duration unavailable")
                continue
            # Manual pins retain the informational score. A handoff needs no fuzzy comparison.
            if book is not None and not strict:
                mine = '|'.join([f"Duration:{self.getRunTimeLength()}min", book.getAuthors(), book.getCleanTitle()])
                theirs = '|'.join([f"Duration:{abook.length}min", abook.getAuthors(), abook.getCleanTitle()])
                abook.matchRate = myx_utilities.fuzzymatch(mine, theirs)[fuzzy_match]
            if delta is not None and not myx_hints.withinTolerance(delta):
                if myx_hints.runtimeRefused(delta, expected, maxDelta, maxPct):
                    #the min-only wording is unchanged (scraped by callers); the percentage is added when that limit is on
                    by = f"{delta:.0f}min" + (f" ({delta / expected * 100:.0f}%)" if maxPct > 0 else "")
                    limits = [f"{maxDelta:.0f}min"] * (maxDelta > 0) + [f"{maxPct:g}%"] * (maxPct > 0)
                    print(f"\tRefusing pinned ASIN {abook.asin}: runtime {abook.length}min differs from expected {expected:.0f}min by {by} ({'limit' if len(limits) == 1 else 'limits'} {' and '.join(limits)})")
                    refused.append("runtime")
                    continue
                print(f"\tWarning: pinned ASIN runtime {abook.length}min differs from expected {expected:.0f}min by {delta:.0f}min")
            if narratorVeto:
                #the file's own tags, not `book`: in mam-audible mode `book` is the MAM row (or None)
                tagged = self.ffprobeBook.narrators if self.ffprobeBook is not None else []
                if myx_names.narratorsDisagree(tagged, abook.narrators, abook.authors):
                    print(f"\tRefusing pinned ASIN {abook.asin}: tagged narrator(s) {', '.join(myx_names.narratorNames(tagged))} "
                          f"not among the product's {', '.join(myx_names.narratorNames(abook.narrators))}")
                    refused.append("narrator")
                    continue
            print(f"Pinned ASIN {abook.asin} accepted: {abook.title} by {abook.getAuthors()}")
            myx_hints.notePinAccepted(self.hintKey, abook.asin)
            self.bestAudibleMatch = abook
            self.matchAttempt = "pinned"
            return abook
        #nothing accepted: do not leave the rejected product behind as a "match" in the log
        self.audibleMatches = []
        if strict:
            print(f"Pass 0 held {self.name}: {', '.join(refused) or 'no usable Audible product'}")
        elif refused:
            print(f"Pinned ASIN {self.pinnedAsin} refused on {' and '.join(dict.fromkeys(refused))}, falling back to search")
        else:
            print(f"Pinned ASIN {self.pinnedAsin} returned no usable Audible product, falling back to search")
        return None

    def ffprobe(self, file):
        #ffprobe the file
        metadata=None
        book=None
        
        try:
            metadata=myx_utilities.probe_file(file)["format"]["tags"]
        except Exception as e:
            #ignore errors
            print ("", end="")
            #print (f"\nffprobe failed on {self.name}: {e}")

        if (metadata is not None):
            #parse and create a book object
            # format|tag:title=In the Likely Event (Unabridged)|tag:artist=Rebecca Yarros|tag:album=In the Likely Event (Unabridged)|tag:AUDIBLE_ASIN=B0BXM2N523
            #{'format': {'tags': {'title': 'MatchUp', 'artist': 'Lee Child - editor, Val McDermid, Charlaine Harris, John Sandford, Kathy Reichs', 'composer': 'Laura Benanti, Dennis Boutsikaris, Gerard Doyle, Linda Emond, January LaVoy, Robert Petkoff, Lee Child', 'album': 'MatchUp'}}}
            book=Book()
            if 'AUDIBLE_ASIN' in metadata: book.asin=metadata["AUDIBLE_ASIN"]
            if 'title' in metadata: book.title=metadata["title"]
            if 'subtitle' in metadata: book.subtitle=metadata["subtitle"]
            #series and part, if provided
            if (('SERIES' in metadata) and ('PART' in metadata)): 
                book.series.append(Series(metadata["SERIES"],metadata["PART"]))
            #parse album, assume it's a series
            if 'album' in metadata: book.series.append(Series(metadata["album"],""))
            #parse authors
            if 'artist' in metadata: 
                #remove everything in parentheses firstm before parsing
                #(upstream appended a nameless Contributor() here, which raises TypeError; this method has no caller)
                book.authors.extend(contributors(re.split(",", metadata["artist"]),
                                                 lambda a: myx_utilities.removeGA(re.sub(r"\([^)]*\)", "", a))))
            #parse narrators
            if 'composer' in metadata: 
                #remove any occurrence of (Narrator)
                book.narrators.extend(contributors(re.split(",", metadata["composer"]),
                                                   lambda n: re.sub(r"\([^)]*\)", "", n)))
        
        #return a book object created from  ffprobe
        self.ffprobeBook=book

        return book

    def _audibleSearchKeys(self, book, cfg):
        """Upstream's search-key construction for one Book: title, authors, narrators, series, keywords and the
        'mamBook' comparison string used for scoring."""
        add_narrators = bool(cfg.get("Config/flags/add_narrators"))
        title = myx_utilities.cleanseTitle(book.title, stripUnabridged=True)

        #Get Authors
        authors=book.getAuthors(delimiter="|", encloser='"', stripaccents=False)

        #Get Narrators
        narrators=book.getNarrators(delimiter="|", encloser='"', stripaccents=False)

        #sometimes Audible returns nothing if there's too much info in the keywords
        series=""
        if (len(book.series)==1):
            series = myx_utilities.cleanseTitle(book.getSeries(), stripUnabridged=True)
        elif len(book.series):
            series = myx_utilities.cleanseTitle(book.series[0].name, stripUnabridged=True)

        if add_narrators:
            keywords=myx_utilities.optimizeKeys(cfg, [myx_utilities.cleanseTitle(title, stripUnabridged=True), 
                                                series,
                                                myx_utilities.cleanseAuthor(book.getAuthors(delimiter=" ")), 
                                                myx_utilities.cleanseAuthor(book.getNarrators(delimiter=" "))])
        else:
            keywords=myx_utilities.optimizeKeys(cfg, [myx_utilities.cleanseTitle(title, stripUnabridged=True), 
                                                series,
                                                myx_utilities.cleanseAuthor(book.getAuthors(delimiter=" "))])

        mamBook = '|'.join([f"Duration:{self.getRunTimeLength()}min", book.getAuthors(), book.getCleanTitle(), series])
        if add_narrators:
            mamBook = '|'.join([mamBook, book.getNarrators()])

        return {"title": title, "authors": authors, "narrators": narrators, "series": series, "keywords": keywords,
                "mamBook": mamBook, "language": book.language}

    def _rankAudible(self, books, book, keys, cfg, hintCandidates=False, requireTitle=False, runtimeAlone=False):
        """Upstream's interactive / best-match selection over Audible products. Sets audibleMatches and
        bestAudibleMatch. requireTitle: a result must match the title (an author match alone is not enough),
        used when the title or authors came from the parsed release name rather than from tags."""
        minMatchRate = int(cfg.get("Config/matchrate"))
        verbose = bool(cfg.get("Config/flags/verbose"))
        add_narrators = bool(cfg.get("Config/flags/add_narrators"))
        interactive = bool(cfg.get("Config/flags/interactive", 0))
        fuzzy_match = cfg.get("Config/fuzzy_match")
        title, mamBook = keys["title"], keys["mamBook"]

        #process search results
        self.audibleMatches=books
        if (self.audibleMatches is not None):
            if (verbose):
                print(f"Found {len(self.audibleMatches)} Audible match(es)\n\n")

            if interactive:
                #display choices to user to pick from; a skeleton per-ASIN answer is not a choice (it would be
                #auto-accepted as the lone result and file the book under an empty title)
                usable = []
                for product in books:
                    abook = myx_audible.product2Book(product)
                    if abook.title:
                        usable.append(product)
                    else:
                        print(f"\tIgnoring Audible result {abook.asin} without a title (incomplete catalog entry)")
                books = usable
                count = len(books)
                if (count == 1):
                    self.bestAudibleMatch=myx_audible.product2Book(books[0])
                elif (count > 1):
                    #There are multiple options, ask the user to pick one
                    booksFound=[]
                    choices=[]
                    for product in books:
                        abook = myx_audible.product2Book(product)
                        booksFound.append(abook)

                        #display
                        print(f"[{len(booksFound)}] {abook.title}({abook.releaseDate}) by {abook.getAuthors()}/{abook.getNarrators()}, Duration: {myx_utilities.getDuration(abook.length)}, Language: {abook.language}, https://www.audible.com/pd/{abook.asin}")
                        choices.append (len(booksFound))

                    #add none
                    print(f"[0] None of the above")                            
                    choices.append (0)

                    choice = myx_utilities.promptChoice (f"Pick a match [0-{len(booksFound)}]:  ", choices)
                    if choice == 0:
                        self.bestAudibleMatch = None
                    else:
                        if verbose: print(f"You've selected [{choice}] {booksFound[choice-1].title}({booksFound[choice-1].releaseDate}) by {booksFound[choice-1].getAuthors()}, ASIN: {booksFound[choice-1].asin}, Language: {booksFound[choice-1].language}")
                        self.bestAudibleMatch=booksFound[choice-1]

            else:
                bestMatchRate=0
                expectedDuration = self.getExpectedDuration()
                scored = []
                #find the best match
                print(f"Finding the best Audible match out of {len(books)} results")
                for product in books:
                    abook=myx_audible.product2Book(product)
                    if not abook.title:
                        #Audible answers some ASIN lookups with a skeleton {asin, asset_details, is_vvab}: not a match
                        print (f"\tIgnoring Audible result {abook.asin} without a title (incomplete catalog entry)")
                        continue
                    #the author is known, check if this book is this authors book
                    #otherwise, if maybe this title is close enough
                    authorOK = bool(not hintCandidates and len(book.authors) and myx_utilities.isThisMyAuthorsBook(book.authors, abook, cfg))
                    if hintCandidates or (authorOK and not requireTitle):
                        #hinted candidates were chosen by the caller: no title/author gate
                        accepted = True
                    elif myx_utilities.isThisMyBookTitle(title, abook, cfg): 
                        accepted = True
                    else:
                        accepted = False
                    if accepted:
                        audibleBook = '|'.join([f"Duration:{abook.length}min", abook.getAuthors(), abook.getCleanTitle(), abook.getSeriesParts()])
                        if add_narrators:
                            audibleBook = '|'.join([audibleBook, abook.getNarrators()])
                    else:
                        print (f"This book doesn't have a matching title or author, checking the next book...")
                        continue        

                    #include this book in the comparison
                    matchRate=myx_utilities.fuzzymatch(mamBook, audibleBook)
                    abook.matchRate=matchRate[fuzzy_match]

                    print(f"\tMatch Rate: {matchRate}\n\tSearch: {mamBook}\n\tResult: {audibleBook}\n\tBest Match Rate: {bestMatchRate}\n")
                    
                    delta = myx_hints.durationDelta(expectedDuration, abook.length)
                    if delta is not None:
                        print(f"\tDuration: {abook.length}min vs expected {expectedDuration:.0f}min (difference {delta:.0f}min)")
                    scored.append((abook, matchRate[fuzzy_match], delta))
                    if (matchRate[fuzzy_match] > bestMatchRate) and (matchRate[fuzzy_match] >= minMatchRate):
                        bestMatchRate=matchRate[fuzzy_match]

                best = myx_hints.pickBest(scored, minMatchRate, requireRate=not (hintCandidates or runtimeAlone))
                if best is not None:
                    abook, rate, delta = best
                    if myx_hints.withinTolerance(delta) and rate < bestMatchRate:
                        print(f"\tDuration match preferred: {abook.title} ({abook.length}min is within {myx_hints.DURATION_TOLERANCE_MIN}min of {expectedDuration:.0f}min, score {rate})")
                    elif (hintCandidates or runtimeAlone) and rate < minMatchRate:
                        what = "Hinted candidate" if hintCandidates else "Title-verified result"
                        print(f"\t{what} accepted on duration: {abook.title} ({abook.length}min vs {expectedDuration:.0f}min, score {rate})")
                    self.bestAudibleMatch=abook
        return self.bestAudibleMatch

    def _runAudibleAttempts(self, client, book, cfg, searchAsin, language, noAsin=False):
        """Run the attempt ladder for `book` (with `searchAsin` on the attempts that carry an ASIN; `noAsin` strips
        the release-name ASIN too) until one attempt yields a match. Sets bestAudibleMatch / matchAttempt; returns
        (products of the last attempt made, the ASIN any attempt was directed at or "", whether Audible answered
        that ASIN lookup: False when the request failed, so the caller can tell a dead ASIN from an outage)."""
        add_narrators = bool(cfg.get("Config/flags/add_narrators"))
        fixid3 = bool(cfg.get("Config/flags/fixid3"))
        hintedTitle = bool(self.hint and self.hint.get("title"))
        books = []
        attempts = self._audibleAttempts(book, cfg, searchAsin, noAsin=noAsin)
        usedAsin = next((sAsin for _, _, sAsin, _ in attempts if sAsin), "")
        asinAnswered = False
        for label, sBook, sAsin, requireTitle in attempts:
            if label == "swapped":
                print(f"No match; retrying with the release name read the other way round: title:{sBook.title!r} authors:{[a.name for a in sBook.authors]}")
            elif label == "parsed-authors":
                print(f"No match; retrying with the authors from the release name: {[a.name for a in sBook.authors]}")
            elif label == "title-only":
                print("No match; retrying the Audible search with the title only")
            elif label == "legacy" and len(attempts) > 1:
                print("No match; retrying with the file's own tags as before")
            if label == "legacy" and ((len(sBook.title) == 0) or (fixid3)) and not hintedTitle:
                #upstream: derive a title from the folder name when the tag is empty (mutates the tag title, as upstream did)
                sBook.title = myx_utilities.getAltTitle (self.name, sBook, cfg)
            keys = self._audibleSearchKeys(sBook, cfg)
            if add_narrators:
                books=myx_audible.getAudibleBook (client, cfg, asin=sAsin, title=keys["title"], authors=keys["authors"], narrators=keys["narrators"], keywords=keys["keywords"], language=language, refresh=self.refresh)
            else:
                books=myx_audible.getAudibleBook (client, cfg, asin=sAsin, title=keys["title"], authors=keys["authors"], keywords=keys["keywords"], language=language, refresh=self.refresh)
            if sAsin and books:
                asinAnswered = True             # a skeleton is an answer; an exception in getAudibleBook yields []
            #title-only: the title is verified by the gate and no author is known to score with, so a runtime
            #within tolerance is accepted on its own (pickBest requireRate=False)
            if self._rankAudible(books, sBook, keys, cfg, requireTitle=requireTitle, runtimeAlone=(label == "title-only")) is not None:
                self.matchAttempt = label
                break
        return books, usedAsin, asinAnswered

    def _audibleAttempts(self, book, cfg, searchAsin, noAsin=False):
        """The ordered search attempts for a book: (label, Book to search with, asin, requireTitle).

        With usable tags (or with parsing disabled) there is exactly one attempt, upstream's. When the release
        name had to supply the title/authors: parsed -> swapped reading -> title only -> upstream's search, so a
        wrong parse can never lose a match upstream would have found."""
        hintedTitle = bool(self.hint and self.hint.get("title"))
        hintedAuthors = bool(self.hint and self.hint.get("authors"))
        interactive = bool(cfg.get("Config/flags/interactive", 0))
        attempts = []
        parsedApplied = []
        #interactive mode auto-accepts a lone result without any gate, which the permissive retries would abuse:
        #a person is choosing, so only upstream's search runs there
        if not (hintedTitle or hintedAuthors or interactive):
            parsedBook, parsedApplied = self.applyParsedName(book, cfg)
        if parsedApplied:
            pAsin = "" if noAsin else (parsedBook.asin if ("asin" in parsedApplied and not searchAsin) else searchAsin)
            # title OR authors from the release name: the author-only gate would accept that
            # author's other books (a leftover "James Patterson - The Guest" folder with a usable
            # id3 title "The Guest" used to file Patterson's Along Came a Spider)
            requireTitle = "title" in parsedApplied or "authors" in parsedApplied
            attempts.append(("parsed", parsedBook, pAsin, requireTitle))
            parsedAuthors = (self.parsedName or {}).get("authors") or []
            if parsedAuthors and "authors" not in parsedApplied and not pAsin and not myx_names.authorsOverlap(
                    [a.name for a in parsedBook.authors], parsedAuthors):
                #the tags name someone else (often the narrator in the artist tag): try the release name's authors
                namedBook = copy.copy(parsedBook)
                namedBook.authors = contributors(parsedAuthors)
                attempts.append(("parsed-authors", namedBook, "", True))
            alt = self.parsedName.get("alternative") if self.parsedName else None
            if alt and not pAsin and "title" in parsedApplied:
                altBook = copy.copy(parsedBook)
                altBook.title, altBook.authors = alt["title"], contributors(alt["authors"])
                attempts.append(("swapped", altBook, "", True))
            if parsedBook.authors and not pAsin:
                soloBook = copy.copy(parsedBook)
                soloBook.authors = []
                attempts.append(("title-only", soloBook, "", True))
        #upstream's search, exactly as before; its getAltTitle step runs when this attempt is reached (see caller)
        attempts.append(("legacy", book, searchAsin, False))
        #drop attempts that would repeat an identical query with a stricter gate (e.g. title-only then legacy when
        #the tag title is good and the artist tag empty): same result set, cannot succeed where the earlier one failed
        seen = set(); unique = []
        for att in attempts:
            label, b, asin_, _ = att
            key = (b.title, tuple(a.name for a in b.authors), asin_)
            if label == "legacy" and (len(b.title) == 0 or bool(cfg.get("Config/flags/fixid3"))):
                key = ("<alt-title>",)                      # legacy will derive a different title: always distinct
            if key in seen:
                continue
            seen.add(key); unique.append(att)
        return unique

    def getAudibleBooks(self, client, book, cfg):
        #Config variables
        add_narrators = bool(cfg.get("Config/flags/add_narrators"))
        fixid3 = bool(cfg.get("Config/flags/fixid3"))
        hintedTitle = bool(self.hint and self.hint.get("title"))

        books=[]
        searchAsin = str(book.asin or "").strip() if book is not None else ""
        if searchAsin and not myx_hints.isAsin(searchAsin):
            #a malformed AUDIBLE_ASIN tag would otherwise be interpolated into the per-ASIN URL and guarantee a miss
            print(f"Ignoring malformed ASIN tag {searchAsin!r}")
            searchAsin = ""
        job = self.hint.get("handoff") if self.hint else None
        if job and cfg.get("Config/metadata") == "audible":
            self.bestAudibleMatch = None
            self.audibleMatches = []
            if not self._handoffMatches(job):
                print(f"Pass 0 held {self.name}: audio files or embedded ASIN disagree")
                return None
            self.pinnedAsin = job["asin"]
            return self.acceptPinnedAsin(client, cfg, book, book.language if book else "english", strict=True)
        if self.pinnedAsin:
            if self.acceptPinnedAsin(client, cfg, book, book.language if book is not None else "english") is not None:
                return self.bestAudibleMatch
            #the pin failed: search by title/author, never by the same ASIN again
            if str(searchAsin).strip().upper() == self.pinnedAsin:
                searchAsin = ""

        hintCandidates = list(self.hint.get("candidates", [])) if self.hint else []
        #_rankAudible returns bestAudibleMatch as it stands: a value left by an earlier search on this book would make
        #the first rung of this one look like a match. Every caller reaches here to search afresh.
        self.bestAudibleMatch = None
        if (book is not None):
            book = self.searchBookFromHint(book)
            language=book.language

            if hintCandidates:
                #caller-supplied candidates: fetched by ASIN, ranked by duration then fuzzy score
                if ((len(book.title) == 0) or (fixid3)) and not hintedTitle:
                    book.title = myx_utilities.getAltTitle (self.name, book, cfg) 
                keys = self._audibleSearchKeys(book, cfg)
                print(f"Fetching {len(hintCandidates)} hinted candidate ASIN(s) for {self.name}")
                books=[]
                for candidate in hintCandidates:
                    books.extend(myx_audible.getAudibleBook (client, cfg, asin=candidate, language=language, refresh=self.refresh) or [])
                if self._rankAudible(books, book, keys, cfg, hintCandidates=True) is not None:
                    self.matchAttempt = "candidates"
            else:
                origTitle = book.title                  # the legacy rung may overwrite it (getAltTitle); the rerun starts clean
                books, usedAsin, asinAnswered = self._runAudibleAttempts(client, book, cfg, searchAsin, language)
                if self.bestAudibleMatch is None and usedAsin and not asinAnswered:
                    #the lookup itself failed (outage, timeout): the tag may well be right, and a search now could file
                    #another edition of the same title for good. Leave the book for the next run, as before.
                    print(f"Tagged ASIN {usedAsin} could not be looked up; leaving the book unmatched for the next run")
                elif self.bestAudibleMatch is None and usedAsin:
                    #The tag (or the [bracketed] release name) named an ASIN Audible has no usable product for (a
                    #skeleton {asin, asset_details, is_vvab} answer: a withdrawn or duplicate listing) or one that fails
                    #the title/author gate. The per-ASIN endpoint ignores the title/author parameters, so nothing else
                    #was tried: search as for a file without an ASIN, through the same gates. Pinned ASINs already fall
                    #back this way (acceptPinnedAsin).
                    print(f"Tagged ASIN {usedAsin} gave no usable Audible match; searching by title and author instead")
                    book.title = origTitle
                    books, _, _ = self._runAudibleAttempts(client, book, cfg, "", language, noAsin=True)
                    if self.bestAudibleMatch is not None:
                        self.matchAttempt = f"asin-fallback:{self.matchAttempt}"
        #end if

        if (books is not None): 
            return self.bestAudibleMatch
        else: 
            return None
        
    def selectMetadataBook(self):
        """The record the target path and OPF are built from: the Audible match, the MAM match or the file's own tags,
        by the metadata source that produced the match."""
        if (self.metadata == "audible"):
            self.metadataBook=self.bestAudibleMatch
        elif (self.metadata == "mam"):
            self.metadataBook=self.bestMAMMatch
        else:
            self.metadataBook=self.ffprobeBook
        return self.metadataBook

    def createHardLinks(self, cfg):
        #Config variables
        dryRun = bool (cfg.get("Config/flags/dry_run"))
        verbose = bool (cfg.get("Config/flags/verbose"))
        no_opf = bool (cfg.get("Config/flags/no_opf"))
        hardlink = bool (cfg.get("Config/flags/hardlink", True))
        add2calibre = bool (cfg.get("Config/flags/ingest_calibre", False))
        calibre_path = cfg.get("Config/target_path/calibre_ingest_path", "")

        metadata = cfg.get("Config/metadata")

        self.selectMetadataBook()

        if (self.metadataBook is not None):
            if (dryRun):
                prefix = "[Dry Run] : "    
            else:
                prefix = ""    

            #for each file for this book                
            for f in self.files:
                #UPDATED 8/30 to allow users to customize target_path formats  
                p = ""
                if ((metadata == "log") and self.isMatched):
                    #the log's paths column is what an earlier run computed, possibly edited by the operator; it must
                    #still lie under one of this run's media roots before anything is linked or copied there
                    p = self.paths
                    if len(p):
                        p = myx_utilities.assertUnderRoot(p, [e["media_path"] for e in (cfg.get("Config/paths") or []) if isinstance(e, dict) and e.get("media_path")] or [f.mediaPath])
                
                if (len(p) == 0):
                    p = f.getConfigTargetPath(cfg, self.metadataBook)

                if hardlink:
                    print (f"{prefix}Hardlinking files for {self.metadataBook.title}")
                else:
                    print (f"{prefix}Copying files for {self.metadataBook.title}")
                print (f"\t\t\tfrom {f.fullPath}\n\t\t\t  to {p}")

                if (not dryRun):
                    if hardlink:
                        #hardlink the file
                        f.hardlinkFile(f.fullPath, p)                   
                    else:
                        #copy the file
                        f.copyFile(f.fullPath, p)

                    #setup Calibre Ingestion Path
                    if ((add2calibre) and len(calibre_path) > 0):
                        #hardlink the file
                        f.hardlinkFile(f.fullPath, calibre_path)                   

                    #generate the OPF file
                    print (f"\tGenerating OPF file ...")
                    if (not no_opf):
                        self.metadataBook.createOPF(p)

    def matchFound(self):
        return bool(((self.bestMAMMatch is not None) or (self.bestAudibleMatch is not None)))
    
    def getLogRecord(self, bf, cfg):
        #MAMBook fields
        book={}
        book["book"]=self.name
        book["file"]=bf.fullPath
        book["sourcePath"]=bf.sourcePath
        book["mediaPath"]=bf.mediaPath
        book["isMatched"]=self.isMatched
        book["isHardLinked"]= bf.isHardlinked
        book["mamCount"]=len(self.mamMatches)
        book["audibleMatchCount"]=len(self.audibleMatches)
        book["metadatasource"]=self.metadata

        #check out the targetpath of the bookfile
        if book["metadatasource"] != "as-is":
            book["paths"]=bf.getConfigTargetPath(cfg, self.metadataBook)

        #Get FFProbe Book
        if (bf.ffprobeBook is not None):
            book=bf.ffprobeBook.getDictionary(book, "id3-")

        #Get MAM Book
        if (self.bestMAMMatch is not None):
            book=self.bestMAMMatch.getDictionary(book, "mam-")

        #Get Audible Book
        if (self.bestAudibleMatch is not None):
            book=self.bestAudibleMatch.getDictionary(book, "adb-")

        return book    

    def isMyBookInMAM (self, cfg, bookFile:BookFile):
        #Config variables
        verbose = bool(cfg.get("Config/flags/verbose"))
        ebooks = bool(cfg.get("Config/flags/ebooks"))
        fuzzy_match = cfg.get("Config/fuzzy_match")
        add_narrators = True

        #search MAM record for this book
        title = f'"{self.bestAudibleMatch.title}"'
        authors=self.bestAudibleMatch.getAuthors(delimiter="|", encloser='"', stripaccents=False)
        extension = f'"{bookFile.getExtension()}"'
    
        # Search using book key and authors (using or search in case the metadata is bad)
        print(f"Searching MAM for\n\tTitle: {title}\n\tauthors:{authors}")
        books = myx_mam.searchMAM(cfg, title, authors, extension)

        if (books is not None):
            #search results found
            for b in books:
                #get torrent links
                self.mamIDs.append(str(b["id"]))

        return len(self.mamIDs)

    def getMAMBooks(self, cfg, bookFile:BookFile):
        #Config variables
        verbose = bool(cfg.get("Config/flags/verbose"))
        ebooks = bool(cfg.get("Config/flags/ebooks"))
        add_narrators = bool(cfg.get("Config/flags/add_narrators"))
        interactive = bool(cfg.get("Config/flags/interactive", 0))
        fuzzy_match = cfg.get("Config/fuzzy_match")

        #search MAM record for this book
        title = f'{bookFile.getFileName()}'
        authors=self.ffprobeBook.getAuthors(delimiter="|", encloser='"', stripaccents=False)
        extension = f'"{bookFile.getExtension()}"'
        #for RANKING (never for the MAM query string) use the parsed release name where the id3 tags are junk
        rankBook, parsedApplied = self.applyParsedName(self.ffprobeBook, cfg) if (self.ffprobeBook is not None and not interactive) else (None, [])
        # when the parse supplied title or authors, the title gate must see the search title
        # (id3 or parsed), not the file basename — otherwise `file.m4b` rejects a correct MAM hit
        rankTitle = rankBook.title if ("title" in parsedApplied or "authors" in parsedApplied) else title
    
        # Search using book key and authors (using or search in case the metadata is bad)
        print(f"Searching MAM for\n\tTitleFilename: {title}\n\tauthors:{authors}")
        # Config/mam/accept_unsnatched: also keep the rows not marked my_snatched (no extra request; pickUnsnatched)
        pool = [] if myx_mam.acceptUnsnatched(cfg) else None
        keep = {} if pool is None else {"unsnatched": pool}
        books=myx_mam.getMAMBook(cfg, titleFilename=title, authors=authors, extension=extension, refresh=self.refresh, **keep)

        # was the author inaccurate? (Maybe it was LastName, FirstName or accented)
        # print (f"Trying again because Filename, Author = {len(self.mamMatches)}")
        if len(books) == 0:
            #try again, without author this time
            print(f"Widening MAM search using just\n\tTitleFilename: {title}")
            books=myx_mam.getMAMBook(cfg, titleFilename=title, extension=extension, refresh=self.refresh, **keep)

        # neither file-name search found a snatched torrent, but they did return rows: accept the one that passes the
        # checks, if there is exactly one (pickUnsnatched); the ranking below then treats it like a snatched one
        # (not when the ranking below does not run: with verbose off it never does, an upstream quirk)
        fromUnsnatched = False
        if len(books) == 0 and pool and (verbose or ebooks):
            books = self.pickUnsnatched(cfg, rankBook if rankBook is not None else self.ffprobeBook, bookFile, pool)
            fromUnsnatched = bool(books)

        #Find the best match
        self.mamMatches = books
        book = rankBook if rankBook is not None else self.ffprobeBook

        if (not ebooks) and (self.mamMatches is not None) and (book is not None):
            if (verbose):
                print(f"Found {len(self.mamMatches)} MAM match(es)\n\n")

                if interactive:
                    #display choices to user to pick from
                    count = len(books)
                    if (count == 1):
                        self.bestMAMMatch=books[0]
                        
                    elif (count > 1):
                        booksFound=[]
                        choices=[]
                        for abook in books:
                            booksFound.append(abook)

                            #display
                            print(f"[{len(booksFound)}] {abook.title}({abook.releaseDate}) by {abook.getAuthors()}, ASIN: {abook.asin}, Language: {abook.language}")
                            choices.append (len(booksFound))
                        
                        #add none
                        print(f"[0] None of the above")                            
                        choices.append (0)

                        choice = myx_utilities.promptChoice (f"Pick a match [0-{len(booksFound)}]:  ", choices)
                        if choice != 0:
                            if verbose: print(f"You've selected [{choice}] {booksFound[choice-1].title}({booksFound[choice-1].releaseDate}) by {booksFound[choice-1].getAuthors()}, ASIN: {booksFound[choice-1].asin}, Language: {booksFound[choice-1].language}")
                            self.bestMAMMatch=booksFound[choice-1]
                        else:
                            self.bestMAMMatch=None

                else:
                    bestMatchRate=0
                    #find the best match
                    print(f"Finding the best MAM match out of {len(books)} results")
                    targetBook = '|'.join([book.title, book.getAuthors(), book.getSeriesParts()])
            
                    for abook in books:
                        #if this book is snatched, include in the match (an accepted unsnatched one passed pickUnsnatched)
                        if abook.snatched or fromUnsnatched:
                            #the author is known, check if this book is this authors book
                            #otherwise, if maybe this title is close enough
                            #print (f"{abook.title} by {abook.authors}...")
                            authorOK = bool(len(book.authors) and myx_utilities.isThisMyAuthorsBook(book.authors, abook, cfg))
                            if authorOK and "title" not in parsedApplied and "authors" not in parsedApplied:
                                mamBook = '|'.join([abook.getAuthors(), abook.getCleanTitle(), abook.getSeriesParts()])
                                if add_narrators:
                                    mamBook = '|'.join([mamBook, abook.getNarrators()])
                            elif myx_utilities.isThisMyBookTitle(rankTitle, abook, cfg): 
                                mamBook = '|'.join([abook.getAuthors(), abook.getCleanTitle(), abook.getSeriesParts()])
                                if add_narrators:
                                    mamBook = '|'.join([mamBook, abook.getNarrators()])
                            else:
                                print (f"This book doesn't have a matching title or author, checking the next book...")
                                continue        

                            #include this book in the comparison
                            matchRate=myx_utilities.fuzzymatch(targetBook, mamBook)
                            abook.matchRate=matchRate[fuzzy_match]

                            print(f"\tMatch Rate: {matchRate}\n\tSearch: {targetBook}\n\tResult: {mamBook}\n\tBest Match Rate: {bestMatchRate}\n")
                            
                            if (matchRate[fuzzy_match] > bestMatchRate):
                                bestMatchRate=matchRate[fuzzy_match]
                                self.bestMAMMatch=abook
        else:
            #no metadata, get the first match?
            if len(self.mamMatches):
                self.bestMAMMatch = books[0]


        if fromUnsnatched and self.bestMAMMatch is not None:
            self.matchAttempt = "mam-unsnatched"
            self.mamAttempt = "unsnatched"

        #pprint(self.bestMAMMatch)
        if (books is not None): 
            return self.bestMAMMatch
        else: 
            return None
    
    def pickUnsnatched(self, cfg, book, bookFile, pool):
        """Config/mam/accept_unsnatched: the file-name searches found rows but none marked my_snatched. That is usually
        the release's own torrent: the hook runs booktree minutes after a download and MAM sets my_snatched later.
        `pool` holds those rows as (key, Book, file types), from both searches. A row is accepted only when it is the
        one row (by MAM id) that has the release's file type, one of its authors (exact, as for snatched rows), the same
        title (sameMamTitle: no sibling volume, part, bundle or other production) and the same series position
        (samePosition: a "Book N" in one title against the other's title or series part); two or more are ambiguous and
        none is used. MAM rows carry no runtime. Returns [the Book] or []."""
        if book is None:
            return []
        parsed = self.getParsedName(book, cfg) or {}
        title = _clip(book.title)
        # a title that only repeats the release name is junk, unless the release name is just the title
        junk = myx_names.isJunkTitle(title) or (myx_names.isJunkTitle(title, parsed.get("source") or self.name) and
                                                _titleWords(parsed.get("title") or "") != _titleWords(title))
        if junk or not book.authors or myx_names.isJunkAuthors(book.authors):
            print("No snatched MAM match; no usable title and author to check the unsnatched ones")
            return []
        ext = bookFile.getExtension().lower()
        rows = {}
        for key, abook, types in pool:
            rows.setdefault(key, (abook, types))
        # the silent checks first: isThisMyAuthorsBook prints the row's title (verbose), and a row that is not ours
        # need not reach stdout
        passed = [abook for abook, types in rows.values()
                  if ext and ext in types and sameMamTitle(title, abook.title, [x.name for x in abook.series])
                  and samePosition(book, abook) and myx_utilities.isThisMyAuthorsBook(book.authors, abook, cfg)]
        if len(passed) == 1:
            print(f"No snatched MAM match; using the only unsnatched one that passes the checks: "
                  f"{_oneLine(passed[0].title)} by {_oneLine(passed[0].getAuthors())}")
            return passed
        if passed:
            print(f"No snatched MAM match; {len(passed)} unsnatched ones pass the checks: ambiguous, not using any")
        else:
            print(f"No snatched MAM match; no unsnatched one passes the title, author and file type check ({len(rows)} row(s))")
        return []

    def getHashKey(self):
        return myx_utilities.getHash(self.name)

    def isCached(self, category, cfg):
        return myx_utilities.isCached(self.getHashKey(),category, cfg)
        
    def cacheMe(self, category, content, cfg):
        return myx_utilities.cacheMe(self.getHashKey(),category, content, cfg) 
        
    def loadFromCache(self, category, cfg):
        return myx_utilities.loadFromCache(self.getHashKey(), category, cfg)


