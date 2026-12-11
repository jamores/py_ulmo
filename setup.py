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
    install_requires=['Jinja2>=2.10',
                      'lxml>=4.4.2',
                      'MarkupSafe',
                      'pynmea2'],
    # additional data files to be included in package
    package_data={'':[]},
    # package classifiers
    classifiers=[
        'Development Status :: 3 - Alpha',
        'Topic :: Software Development :: Code Generators',
        'License :: OSI Approved :: MIT License'
    ]
)
