from setuptools import setup,find_packages
import os

# current filesystem location
HERE = os.path.abspath(os.path.dirname(__file__))
# find generator packages
pkgs = find_packages(where=HERE,exclude=['tests','support'])
# import '__about__.py' file as dictionary
about = {}
with open(os.path.join(HERE,pkgs[0],"__about__.py")) as fp:
    exec(fp.read(),about)

# support funtion to get README file contents
def read(fname):
    return(open(os.path.join(HERE,fname)).read())

# setuptools stuff
setup(
	name=pkgs[0],
	version=about.get('__version__','0.0.0'),
	author=about.get('__author__'),
	description=about.get('__brief__'),
    long_description=read('README.md'),
	license="MIT",
	py_modules=[],
	packages=pkgs,
    # additional packages that will be installed when this one is
    install_requires=['pynmea2', 'pyserial'],
    # web display pages, served from memory by ulmo.web
    package_data={'ulmo':['www/*']},
    # 'ulmo' command: NMEA listener (UDP or serial) + web display
    entry_points={'console_scripts':['ulmo=ulmo.web:main']},
    # package classifiers
    classifiers=[
        'Development Status :: 3 - Alpha',
        'Topic :: Scientific/Engineering :: GIS',
        'License :: OSI Approved :: MIT License'
    ]
)
